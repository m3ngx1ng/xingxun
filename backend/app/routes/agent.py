"""内置安全智能体的对外接口：模型配置、资产配置、会话、对话与运行状态。"""
import re
from urllib.parse import quote

from flask import Response, request
from flask_restx import Namespace, Resource

from app import celerytask, utils
from app.agent import (
    actions, assets, authorization, capabilities, definitions, findings, llm, mcp,
    prompts, store, tools, toolbox_tools, triggers, usage, workspace,
)
from app.agent import config as agent_config
from app.utils.conn import conn_db

ns = Namespace('agent', description="内置安全智能体")

logger = utils.get_logger()

MAX_INPUT_CHARS = 8000
FORCED_SKILL_RE = re.compile(r'^/skill:([a-z0-9-]{1,64})\s*(.*)$', re.S)


def _ret(data=None, code=200, message='success'):
    return {'code': code, 'message': message, 'data': data}


def _fail(message, code=400):
    return {'code': code, 'message': message}


def _body():
    value = request.json
    return value if isinstance(value, dict) else {}


def _acting():
    """当前操作人，用于版本发布与复核留痕。"""
    identity = utils.user_login_header()
    if isinstance(identity, dict):
        return str(identity.get("username") or "")
    return ""


@ns.route('/config')
class AgentConfig(Resource):
    @utils.auth
    def get(self):
        """读取模型配置；密钥只返回掩码。"""
        config = agent_config.load()
        data = agent_config.masked(config)
        data['ready'] = agent_config.is_ready(config)
        # 01：内置提示词按当前模板返回，前端「填入内置正文」拿到的就是实际生效的正文。
        data['system_prompt_default'] = prompts.prompt_content(config.get('prompt_mode'))
        # 02：内置提示词模板清单，前端据此提供「标准分析 / 渗透测试」二选一。
        data['prompt_presets'] = prompts.presets()
        return _ret(data)


@ns.route('/models')
class AgentModels(Resource):
    @utils.auth
    def post(self):
        """按当前或提交的接口地址拉取模型列表，便于配置页选择。"""
        body = _body()
        config = agent_config.load()
        base_url = str(body.get('base_url') or config['base_url']).strip()
        api_key = str(body.get('api_key') or '').strip()
        if not api_key or api_key == agent_config.MASK:
            api_key = config.get('api_key', '')
        if not base_url or not api_key:
            return _fail('请先填写模型接口地址与密钥')
        try:
            names = llm.list_models(base_url, api_key)
        except llm.AgentError as exc:
            return _fail(str(exc))
        return _ret({'models': names})


@ns.route('/tools')
class AgentToolList(Resource):
    @utils.auth
    def get(self):
        """当前可用的平台能力清单，含只读工具与需要人工确认的动作。"""
        return _ret({'items': tools.describe() + actions.describe()})


@ns.route('/actions')
class AgentActions(Resource):
    @utils.auth
    def get(self):
        """待确认动作列表：按会话与状态过滤，供对话页面展示确认卡片。"""
        try:
            items = actions.list_actions(
                conversation_id=request.args.get('conversation_id', ''),
                status=request.args.get('status', ''),
                limit=request.args.get('limit', 100, type=int) or 100,
            )
        except ValueError as exc:
            return _fail(str(exc))
        return _ret({
            'items': items,
            'statuses': [{'value': key, 'label': label}
                         for key, label in actions.STATUS_LABELS.items()],
            'types': [{'value': key, 'label': label}
                      for key, label in actions.ACTION_LABELS.items()],
        })


@ns.route('/actions/<string:action_id>/confirm')
class AgentActionConfirm(Resource):
    @utils.auth
    def post(self, action_id):
        """人工确认后才真正下发任务、创建资产组或计划任务。"""
        try:
            result = actions.confirm(action_id)
        except ValueError as exc:
            return _fail(str(exc))
        if result.get('status') == actions.STATUS_FAILED:
            return _ret(result, message='执行失败：{}'.format(result.get('error', '')))
        logger.info('智能体动作已确认执行：%s', action_id)
        return _ret(result)


@ns.route('/actions/<string:action_id>/cancel')
class AgentActionCancel(Resource):
    @utils.auth
    def post(self, action_id):
        try:
            return _ret(actions.cancel(action_id))
        except ValueError as exc:
            return _fail(str(exc))


@ns.route('/conversations')
class AgentConversations(Resource):
    @utils.auth
    def get(self):
        return _ret({'items': store.list_conversations()})

    @utils.auth
    def post(self):
        return _ret({'id': store.create_conversation()})


@ns.route('/conversations/<string:conversation_id>/messages')
class AgentMessages(Resource):
    @utils.auth
    def get(self, conversation_id):
        try:
            store.get_conversation(conversation_id)
        except ValueError as exc:
            return _fail(str(exc))
        return _ret({'items': store.list_messages(conversation_id)})


@ns.route('/conversations/<string:conversation_id>')
class AgentConversation(Resource):
    @utils.auth
    def delete(self, conversation_id):
        """删除会话及其消息、运行事件与工作空间文件。"""
        try:
            result = store.delete_conversation(conversation_id)
        except ValueError as exc:
            return _fail(str(exc))
        logger.info('智能体会话已删除：%s', conversation_id)
        return _ret(result)


@ns.route('/conversations/<string:conversation_id>/files')
class AgentWorkspaceFiles(Resource):
    @utils.auth
    def get(self, conversation_id):
        """工作空间文件清单。"""
        try:
            store.get_conversation(conversation_id)
        except ValueError as exc:
            return _fail(str(exc))
        return _ret({
            'items': workspace.list_files(conversation_id),
            'max_file_mb': workspace.MAX_FILE_BYTES // (1024 * 1024),
        })

    @utils.auth
    def post(self, conversation_id):
        """上传文件到工作空间；同名覆盖。"""
        try:
            store.get_conversation(conversation_id)
        except ValueError as exc:
            return _fail(str(exc))
        file = request.files.get('file')
        if not file or not file.filename:
            return _fail('请选择要上传的文件')
        data = file.read(workspace.MAX_FILE_BYTES + 1)
        if len(data) > workspace.MAX_FILE_BYTES:
            return _fail('单个文件不能超过 {} MB'.format(
                workspace.MAX_FILE_BYTES // (1024 * 1024)))
        try:
            result = workspace.write(
                conversation_id, file.filename, data,
                source=workspace.SOURCE_USER,
                content_type=file.mimetype or 'application/octet-stream',
            )
        except ValueError as exc:
            return _fail(str(exc))
        return _ret(result)


@ns.route('/conversations/<string:conversation_id>/files/<path:file_path>')
class AgentWorkspaceFile(Resource):
    @utils.auth
    def get(self, conversation_id, file_path):
        """下载工作空间文件。"""
        try:
            document = workspace.read_document(conversation_id, file_path)
        except ValueError as exc:
            return _fail(str(exc))
        if not document:
            return _fail('文件不存在', 404)
        filename = str(document.get('path') or file_path).rsplit('/', 1)[-1] or 'file'
        response = Response(document.get('data') or b'', mimetype='application/octet-stream')
        response.headers['Content-Disposition'] = "attachment; filename*=UTF-8''{}".format(
            quote(filename))
        return response

    @utils.auth
    def delete(self, conversation_id, file_path):
        try:
            workspace.delete(conversation_id, file_path)
        except ValueError as exc:
            return _fail(str(exc))
        return _ret({'deleted': True})


@ns.route('/chat')
class AgentChat(Resource):
    @utils.auth
    def post(self):
        """提交一次提问，异步执行并把 run_id 返回给前端轮询。"""
        body = _body()
        message = str(body.get('message') or '').strip()
        if not message:
            return _fail('请输入要分析的内容')
        if len(message) > MAX_INPUT_CHARS:
            return _fail('单次输入不能超过 {} 字'.format(MAX_INPUT_CHARS))

        config = agent_config.load()
        if not agent_config.is_ready(config):
            return _fail('尚未配置模型，请先完成模型设置')

        forced_skill = ''
        question = message
        match = FORCED_SKILL_RE.match(message)
        if match:
            forced_skill = match.group(1)
            if not assets.skill_detail(forced_skill):
                return _fail('技能「{}」不存在或未启用'.format(forced_skill))
            question = match.group(2).strip() or '请按技能 {} 的步骤执行。'.format(forced_skill)

        conversation_id = str(body.get('conversation_id') or '').strip()
        definition_id = str(body.get('definition_id') or '').strip()
        snapshot = None
        version_id = ''
        version_no = 0
        if definition_id:
            try:
                resolved = definitions.snapshot_for(definition_id)
            except ValueError as exc:
                return _fail(str(exc))
            snapshot = resolved['snapshot']
            version_id = resolved['version_id']
            version_no = resolved['version_no']
            # 01：定义限定了技能范围时，强制调用的技能必须在其范围内。
            allowed_skills = snapshot.get('skills')
            if forced_skill and allowed_skills is not None and forced_skill not in allowed_skills:
                return _fail('该智能体未启用技能「{}」'.format(forced_skill))

        try:
            if conversation_id:
                store.get_conversation(conversation_id)
                store.touch_conversation(conversation_id)
            else:
                conversation_id = store.create_conversation(message[:30])
        except ValueError as exc:
            return _fail(str(exc))

        # 01：同一会话已有运行在分析时，新消息直接插队：先打断旧运行，再立即执行新问题。
        try:
            interrupted = store.interrupt_active_runs(
                conversation_id, reason='已被用户的新消息打断')
            if interrupted:
                actions.cancel_pending_for_runs(interrupted)
                logger.info('用户新消息插队，中断运行：%s', interrupted)
        except Exception:
            logger.exception('中断会话进行中的运行失败：%s', conversation_id)

        run_id = store.create_run(
            conversation_id, question, forced_skill,
            definition_id=definition_id, version_id=version_id,
            version_no=version_no, config_snapshot=snapshot,
        )
        store.add_message(conversation_id, run_id, 'user', message)
        try:
            celerytask.agent_run_task.delay(run_id)
        except Exception:
            logger.exception('智能体运行任务入队失败：%s', run_id)
            store.finish_run(run_id, store.RUN_ERROR, error='任务入队失败，请检查消息队列服务')
            return _fail('任务入队失败，请检查消息队列服务', 500)

        logger.info('智能体提交分析：会话=%s 运行=%s', conversation_id, run_id)
        return _ret({'run_id': run_id, 'conversation_id': conversation_id})


@ns.route('/runs/<string:run_id>')
class AgentRun(Resource):
    @utils.auth
    def get(self, run_id):
        """按 after_seq 增量返回运行状态与事件，前端轮询使用。"""
        after_seq = request.args.get('after_seq', 0, type=int) or 0
        try:
            record = store.get_run(run_id)
        except ValueError as exc:
            return _fail(str(exc))
        events = store.list_events(run_id, after_seq)
        return _ret({
            'id': run_id,
            'status': record.get('status', ''),
            'output': record.get('output', ''),
            'error': record.get('error', ''),
            'tool_calls': record.get('tool_calls', 0),
            'continuation': bool(record.get('is_continuation')),
            'events': events,
            'next_seq': events[-1]['seq'] if events else after_seq,
        })


@ns.route('/runs/<string:run_id>/stop')
class AgentRunStop(Resource):
    @utils.auth
    def post(self, run_id):
        try:
            changed = store.request_stop(run_id)
        except ValueError as exc:
            return _fail(str(exc))
        return _ret({'stopped': changed})


class _AssetApi(Resource):
    """技能与快捷指令的公共读写逻辑，仅资产类型不同。"""

    asset_type = assets.SKILL

    @utils.auth
    def get(self):
        try:
            assets.ensure_builtin()
        except Exception:
            # 02：内置资产写入失败不影响读取已有配置。
            logger.exception('内置智能体资产写入失败')
        try:
            return _ret({'items': assets.list_assets(self.asset_type)})
        except ValueError as exc:
            return _fail(str(exc))

    @utils.auth
    def post(self):
        try:
            return _ret(assets.upsert(self.asset_type, _body()))
        except ValueError as exc:
            return _fail(str(exc))


@ns.route('/skills')
class AgentSkills(_AssetApi):
    asset_type = assets.SKILL


@ns.route('/skills/import')
class AgentSkillImport(Resource):
    @utils.auth
    def post(self):
        """上传 .md 技能文件或 .zip 技能包，逐个解析为技能。"""
        file = request.files.get('file')
        if not file or not file.filename:
            return _fail('请选择要上传的技能文件')
        data = file.read(assets.MAX_UPLOAD_BYTES + 1)
        if len(data) > assets.MAX_UPLOAD_BYTES:
            return _fail('技能包不能超过 {} MB'.format(assets.MAX_UPLOAD_BYTES // (1024 * 1024)))
        try:
            result = assets.import_skills(file.filename, data)
        except ValueError as exc:
            return _fail(str(exc))
        logger.info('技能包导入完成：成功 %s 个，跳过 %s 个',
                    len(result['imported']), len(result['skipped']))
        return _ret(result)


@ns.route('/skills/<string:asset_id>')
class AgentSkill(Resource):
    @utils.auth
    def delete(self, asset_id):
        try:
            assets.delete(asset_id)
        except ValueError as exc:
            return _fail(str(exc))
        return _ret({'deleted': True})


@ns.route('/skills/<string:asset_id>/files')
class AgentSkillFiles(Resource):
    @utils.auth
    def get(self, asset_id):
        """技能附属文件清单，供查看与下载。"""
        return _ret({'items': assets.list_files(asset_id)})


@ns.route('/skills/<string:asset_id>/files/<path:file_path>')
class AgentSkillFile(Resource):
    @utils.auth
    def get(self, asset_id, file_path):
        """下载技能附属文件；路径限定为技能目录内的相对路径。"""
        document = assets.read_file(asset_id, file_path)
        if not document:
            return _fail('文件不存在', 404)
        filename = str(file_path).rsplit('/', 1)[-1] or 'file'
        response = Response(document.get('data') or b'', mimetype='application/octet-stream')
        response.headers['Content-Disposition'] = "attachment; filename*=UTF-8''{}".format(
            quote(filename))
        return response


@ns.route('/prompts/builtin')
class AgentBuiltinPrompt(Resource):
    @utils.auth
    def get(self):
        """读取内置提示词正文：定义与模型设置可先填入再自行修改。"""
        mode = str(request.args.get('mode') or prompts.DEFAULT_PROMPT_MODE).strip()
        item = prompts.PROMPTS.get(mode)
        if not item:
            return _fail('未知的内置提示词模板')
        return _ret({
            'mode': mode,
            'label': item['label'],
            'description': item['description'],
            'content': item['content'],
        })


@ns.route('/prompts')
class AgentPrompts(_AssetApi):
    asset_type = assets.PROMPT


@ns.route('/prompts/<string:asset_id>')
class AgentPrompt(Resource):
    @utils.auth
    def delete(self, asset_id):
        try:
            assets.delete(asset_id)
        except ValueError as exc:
            return _fail(str(exc))
        return _ret({'deleted': True})


@ns.route('/mcp')
class AgentMcp(Resource):
    @utils.auth
    def get(self):
        """读取外部 MCP 服务配置，疑似凭证按掩码返回。"""
        return _ret(mcp.masked(mcp.load()))

    @utils.auth
    def post(self):
        """保存外部 MCP 服务配置；命令与地址只来自用户输入。"""
        try:
            config = mcp.normalize(_body(), mcp.load())
        except ValueError as exc:
            return _fail(str(exc))
        conn_db('system_config').update_one(
            {'_id': 'general_config'},
            {'$set': {mcp.CONFIG_KEY: config}},
            upsert=True,
        )
        logger.info('外部 MCP 服务配置已更新，共 %s 个', len(config['mcpServers']))
        return _ret(mcp.masked(config))


@ns.route('/mcp/test')
class AgentMcpTest(Resource):
    @utils.auth
    def post(self):
        """连接指定服务并列出工具，用于保存前自检。"""
        body = _body()
        name = str(body.get('name') or '').strip()
        entry = body.get('entry')
        if not isinstance(entry, dict):
            entry = (mcp.load().get('mcpServers') or {}).get(name)
        if not isinstance(entry, dict):
            return _fail('请提供服务名称与配置')
        try:
            return _ret(mcp.probe(name, entry, mcp.load()))
        except ValueError as exc:
            return _fail(str(exc))


@ns.route('/definitions')
class AgentDefinitions(Resource):
    @utils.auth
    def get(self):
        """智能体定义列表；只读成员也能查看当前生效配置。"""
        return _ret({'items': definitions.list_definitions()})

    @utils.auth
    def post(self):
        """新建或更新定义草稿；发布后生成不可变版本。"""
        try:
            definition_id = definitions.save_definition(_body(), acting=_acting())
        except ValueError as exc:
            return _fail(str(exc))
        return _ret({'id': definition_id})


@ns.route('/definitions/<string:definition_id>')
class AgentDefinition(Resource):
    @utils.auth
    def get(self, definition_id):
        try:
            return _ret(definitions.serialize(definitions.get_definition(definition_id)))
        except ValueError as exc:
            return _fail(str(exc))

    @utils.auth
    def delete(self, definition_id):
        try:
            definitions.delete_definition(definition_id)
        except ValueError as exc:
            return _fail(str(exc))
        return _ret({'deleted': True})


@ns.route('/definitions/<string:definition_id>/publish')
class AgentDefinitionPublish(Resource):
    @utils.auth
    def post(self, definition_id):
        body = _body()
        try:
            return _ret(definitions.publish(
                definition_id, str(body.get('note') or ''), _acting()))
        except ValueError as exc:
            return _fail(str(exc))


@ns.route('/definitions/<string:definition_id>/versions')
class AgentDefinitionVersions(Resource):
    @utils.auth
    def get(self, definition_id):
        try:
            return _ret({'items': definitions.list_versions(definition_id)})
        except ValueError as exc:
            return _fail(str(exc))


@ns.route('/findings')
class AgentFindings(Resource):
    @utils.auth
    def get(self):
        """发现列表：按状态、级别与关键词过滤。"""
        try:
            return _ret(findings.list_findings(
                status=request.args.get('status', ''),
                severity=request.args.get('severity', ''),
                keyword=request.args.get('keyword', ''),
                page=request.args.get('page', 1, type=int) or 1,
                size=request.args.get('size', 20, type=int) or 20,
            ))
        except ValueError as exc:
            return _fail(str(exc))


@ns.route('/findings/summary')
class AgentFindingSummary(Resource):
    @utils.auth
    def get(self):
        return _ret(findings.summary())


@ns.route('/findings/<string:finding_id>/review')
class AgentFindingReview(Resource):
    @utils.auth
    def post(self, finding_id):
        """人工复核发现，推进状态并记录原因。"""
        try:
            return _ret(findings.review(finding_id, _body(), _acting()))
        except ValueError as exc:
            return _fail(str(exc))


@ns.route('/usage/summary')
class AgentUsageSummary(Resource):
    @utils.auth
    def get(self):
        """用量与预算：按天汇总 token、费用与当日配额。"""
        days = request.args.get('days', 7, type=int) or 7
        return _ret(usage.summary(days))


@ns.route('/triggers')
class AgentTriggers(Resource):
    @utils.auth
    def get(self):
        return _ret({
            'items': triggers.list_triggers(),
            'events': [{'value': item, 'label': triggers.EVENT_LABELS[item]}
                       for item in triggers.EVENTS],
            'task_types': [{'value': item, 'label': triggers.TASK_TYPE_LABELS[item]}
                           for item in triggers.TASK_TYPES],
        })

    @utils.auth
    def post(self):
        body = _body()
        try:
            trigger_id = triggers.save_trigger(body, _acting())
        except ValueError as exc:
            return _fail(str(exc))
        return _ret({'id': trigger_id})


@ns.route('/triggers/<string:trigger_id>')
class AgentTrigger(Resource):
    @utils.auth
    def delete(self, trigger_id):
        try:
            triggers.delete_trigger(trigger_id)
        except ValueError as exc:
            return _fail(str(exc))
        return _ret({'deleted': True})


@ns.route('/triggers/<string:trigger_id>/run')
class AgentTriggerRun(Resource):
    @utils.auth
    def post(self, trigger_id):
        """按指定任务手动触发一次，用于验证规则是否可用。"""
        task_id = str(_body().get('task_id') or '').strip()
        if not task_id:
            return _fail('请填写要触发的任务ID')
        try:
            created = triggers.run_now(trigger_id, task_id)
        except ValueError as exc:
            return _fail(str(exc))
        if not created:
            return _fail('该任务已达到触发上限或仍在节流期内')
        return _ret({'outbox': created})


@ns.route('/triggers/outbox')
class AgentTriggerOutbox(Resource):
    @utils.auth
    def get(self):
        """最近的自动触发记录，便于排查是否按时执行。"""
        limit = request.args.get('limit', 50, type=int) or 50
        return _ret({'items': triggers.list_outbox(limit)})


@ns.route('/capabilities')
class AgentCapabilities(Resource):
    @utils.auth
    def get(self):
        """能力注册表：内置工具、外部 MCP 与工具库的统一清单。"""
        try:
            capabilities.sync()
        except Exception:
            logger.exception('能力注册表同步失败')
        return _ret({
            'items': capabilities.list_capabilities(),
            'kinds': [{'value': item, 'label': capabilities.KIND_LABELS[item]}
                      for item in capabilities.KINDS],
            'risks': [{'value': item, 'label': capabilities.RISK_LABELS[item]}
                      for item in capabilities.RISKS],
            'groups': list(capabilities.GROUPS),
        })

    @utils.auth
    def post(self):
        """调整能力的启用状态与审批要求；风险等级由平台判定，不可改。"""
        body = _body()
        key = str(body.get('key') or '').strip()
        try:
            return _ret(capabilities.update_capability(key, body))
        except ValueError as exc:
            return _fail(str(exc))


@ns.route('/authorizations')
class AgentAuthorizations(Resource):
    @utils.auth
    def get(self):
        return _ret({
            'items': authorization.list_records(),
            'statuses': [{'value': item, 'label': authorization.STATUS_LABELS[item]}
                         for item in authorization.STATUSES],
            'mode': authorization.mode(),
            'mode_label': authorization.MODE_LABELS[authorization.mode()],
            'modes': [{'value': item, 'label': authorization.MODE_LABELS[item]}
                      for item in authorization.MODES],
        })

    @utils.auth
    def post(self):
        """提交授权申请；管理员审批后才进入生效中。"""
        try:
            record_id = authorization.create(_body(), _acting())
        except ValueError as exc:
            return _fail(str(exc))
        return _ret({'id': record_id})


@ns.route('/authorizations/mode')
class AgentAuthorizationMode(Resource):
    @utils.auth
    def post(self):
        """切换授权模式：manual 按范围，full 为全授权（Hack 模式）。"""
        body = _body()
        try:
            result = authorization.set_mode(body.get('mode'), _acting())
        except ValueError as exc:
            return _fail(str(exc))
        logger.warning('授权模式切换为 %s，操作人=%s', result['mode'], _acting() or 'API')
        return _ret(result)


@ns.route('/authorizations/<string:record_id>/approve')
class AgentAuthorizationApprove(Resource):
    @utils.auth
    def post(self, record_id):
        try:
            return _ret(authorization.approve(record_id, _acting()))
        except ValueError as exc:
            return _fail(str(exc))


@ns.route('/authorizations/<string:record_id>/revoke')
class AgentAuthorizationRevoke(Resource):
    @utils.auth
    def post(self, record_id):
        body = _body()
        try:
            return _ret(authorization.revoke(record_id, body.get('reason'), _acting()))
        except ValueError as exc:
            return _fail(str(exc))


@ns.route('/authorizations/<string:record_id>')
class AgentAuthorization(Resource):
    @utils.auth
    def delete(self, record_id):
        try:
            authorization.delete_record(record_id)
        except ValueError as exc:
            return _fail(str(exc))
        return _ret({'deleted': True})
