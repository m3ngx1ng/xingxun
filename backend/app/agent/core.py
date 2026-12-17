"""智能体执行循环：模型决策 → 工具执行 → 结果回填，全程写入事件流。"""
import json

from app import utils
from app.agent import assets
from app.agent import config as agent_config
from app.agent import capabilities, definitions, llm, mcp, prompts, store, tools, triggers, usage

logger = utils.get_logger()

PREVIEW_CHARS = 1200
# 轮次上限只作为死循环保护，不再暴露给用户配置。
MAX_TURNS = 40
# 按字符估算 token：中文约 1 字 1 token，取 1 作为保守系数，避免超出上下文。
CHARS_PER_TOKEN = 1
RESERVED_CHARS = 1024


def _preview(value):
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)
    if len(text) <= PREVIEW_CHARS:
        return text
    return text[:PREVIEW_CHARS] + '…（已截断）'


def _parse_tool_calls(raw_calls):
    """把模型返回的工具调用整理成 (call_id, name, arguments)；参数非法时保留占位。"""
    result = []
    for call in raw_calls or []:
        function = call.get('function') or {}
        name = str(function.get('name') or '')
        raw_arguments = function.get('arguments')
        try:
            arguments = json.loads(raw_arguments) if isinstance(raw_arguments, str) else raw_arguments
        except ValueError:
            arguments = None
        if not isinstance(arguments, dict):
            arguments = None
        result.append((str(call.get('id') or ''), name, arguments))
    return result


def _finish(run_id, conversation_id, status, output, error='', token_usage=None, tool_count=0):
    store.update_run(run_id, tool_calls=tool_count)
    # 01：先写入回复消息再标记结束，前端看到终态后重新拉取消息一定能取到结果。
    if output:
        store.add_message(conversation_id, run_id, 'assistant', output)
    elif status == store.RUN_ERROR and error:
        # 02：失败也要在会话里留下记录，刷新后仍能看到原因。
        store.add_message(conversation_id, run_id, 'assistant', '分析失败：' + error)
    store.finish_run(run_id, status, output=output, error=error, usage=token_usage)
    try:
        # 03：用量按运行记录落库，成功、失败与停止都会统计；自动触发的运行再推送摘要。
        finished = store.get_run(run_id)
        usage.record(finished)
        triggers.notify_run(finished)
    except Exception:
        logger.exception('智能体运行收尾失败：%s', run_id)
    try:
        # 04：运行期间用户已确认或取消的动作，在收尾后自动发起续跑。
        from app.agent import actions
        actions.resume_after_run_finish(run_id)
    except Exception:
        logger.exception('智能体动作续跑触发失败：%s', run_id)


def _history_chars(config, system_prompt, question):
    """按上下文预算计算历史可用字符数：预留输出 token 与固定开销。"""
    limit = int(config.get('context_limit') or 128000)
    reserve = int(config.get('max_output_tokens') or 16384)
    budget = max(0, limit - reserve - RESERVED_CHARS) * CHARS_PER_TOKEN
    return max(0, budget - len(system_prompt) - len(question))


SUMMARY_MAX_CHARS = 1200
SUMMARY_ENTRY_PREVIEW = 600


def _summarize_history(config, old_summary, dropped):
    """把超预算的更早历史滚动压缩成会话摘要；返回 (摘要文本, 本次用量)。"""
    lines = []
    if old_summary:
        lines.append('已有摘要：')
        lines.append(old_summary)
        lines.append('')
    lines.append('新增的需要压缩的对话：')
    for item in dropped:
        lines.append('{}：{}'.format(
            '用户' if item.get('role') == 'user' else '助手',
            str(item.get('content') or '')[:SUMMARY_ENTRY_PREVIEW]))
    prompt = (
        '请把以下安全分析对话历史压缩成不超过 {} 字的中文要点，'
        '保留：分析过的目标、已得出的结论、关键 ID（任务/资产/记录）、'
        '尚未完成的事项与用户的特殊要求；省略过程细节。'
        '直接输出要点，不要额外解释。\n\n{}'
    ).format(SUMMARY_MAX_CHARS, '\n'.join(lines))
    reply, usage = llm.chat(config, [{'role': 'user', 'content': prompt}], [])
    return str(reply.get('content') or '').strip(), usage or {}


def _build_messages(record, run_id, config, skill_names=None):
    system_prompt = prompts.build_system_prompt(config, skill_names)
    question = _user_content(record)
    conversation_id = record.get('conversation_id', '')
    try:
        conversation = store.get_conversation(conversation_id)
    except ValueError:
        conversation = {}
    summary = str(conversation.get('summary') or '')
    before_id = str(conversation.get('summary_before') or '')

    history, dropped = store.recent_history(
        conversation_id, run_id,
        max(0, _history_chars(config, system_prompt, question) - len(summary)),
        after_id=before_id)
    summary_usage = {}
    if dropped:
        # 06：历史超出预算时滚动压缩为摘要并落库，而不是直接丢弃更早对话。
        try:
            summary, summary_usage = _summarize_history(config, summary, dropped)
            before_id = dropped[-1]['id']
            store.update_conversation_summary(conversation_id, summary, before_id)
        except Exception:
            logger.exception('智能体历史摘要失败，本次按直接截断处理：%s', run_id)
    if summary:
        system_prompt += '\n\n# 之前会话摘要（更早的对话已压缩为要点）\n' + summary

    messages = [{'role': 'system', 'content': system_prompt}]
    messages.extend(history)
    messages.append({'role': 'user', 'content': question})
    return messages, summary_usage


def _user_content(record):
    """用户显式指定技能时，把技能正文按 pi 的 <skill> 形式放在问题之前。"""
    question = str(record.get('input') or '')
    forced = str(record.get('forced_skill') or '')
    if not forced:
        return question
    detail = assets.skill_detail(forced)
    if not detail:
        return question
    block = '<skill name="{}">\n{}\n</skill>'.format(forced, detail['content'])
    return block + '\n\n' + (question or '请按上述技能执行。')


def _open_external(run_id, names=None):
    """连接用户配置的外部 MCP 服务；失败只提示，不阻断平台内置工具。"""
    config = mcp.load()
    if not config.get('mcpServers'):
        return None
    bundle, errors = mcp.open_bundle(config, names)
    for item in errors:
        store.add_event(run_id, 'status', {
            'text': '外部工具「{}」连接失败：{}'.format(item['name'], item['error']),
        })
    if not bundle.sessions:
        bundle.close()
        return None
    return bundle


def _tool_context(record, run_id):
    """工具执行上下文：发现入库需要知道是哪次运行、哪个定义产生的结论。"""
    return {
        'run_id': run_id,
        'conversation_id': record.get('conversation_id', ''),
        'definition_id': record.get('definition_id', ''),
        'version_id': record.get('version_id', ''),
    }


def run(run_id):
    """执行一次运行；所有异常都在这里收敛成可读错误，不抛出到 Celery。"""
    record = store.get_run(run_id)
    # 01：排队期间已被停止或已结束的运行不再执行。
    if record.get('status') in store.TERMINAL_STATUSES:
        return
    conversation_id = record.get('conversation_id', '')
    # 02：定义快照在提交时已固化到运行记录，这里只读快照，运行中改定义不影响本次执行。
    snapshot = record.get('config_snapshot') or {}
    skill_names = snapshot.get('skills')
    capability_keys = snapshot.get('capabilities')
    mcp_names = definitions.mcp_scope(snapshot)
    config = definitions.merge_config(agent_config.load(), snapshot)
    if not agent_config.is_ready(config):
        message = '尚未配置模型，请先在智能体页面的模型设置中填写接口地址、密钥与模型名称'
        store.add_event(run_id, 'error', {'text': message})
        _finish(run_id, conversation_id, store.RUN_ERROR, '', message)
        return

    quota = usage.quota()
    if quota.get('exceeded'):
        message = '今日 token 用量已达上限（{} / {}），请在模型设置中调整每日预算或明日再试'.format(
            quota.get('used', 0), quota.get('limit', 0))
        store.add_event(run_id, 'error', {'text': message})
        _finish(run_id, conversation_id, store.RUN_ERROR, '', message)
        return

    store.update_run(run_id, status=store.RUN_RUNNING, started_at=store.now_text())
    store.add_event(run_id, 'status', {'text': '开始分析'})

    messages, summary_usage = _build_messages(record, run_id, config, skill_names)
    tool_context = _tool_context(record, run_id)
    bundle = None
    last_text = ''
    usage_tokens = dict(summary_usage)
    tool_count = 0
    stop_reason = ''
    stopped_by_user = False

    try:
        bundle = _open_external(run_id, mcp_names)
        tool_specs = capabilities.specs(capability_keys)
        if bundle:
            tool_specs.extend(bundle.specs())

        for turn in range(1, MAX_TURNS + 1):
            if store.is_stop_requested(run_id):
                stopped_by_user = True
                break

            store.add_event(run_id, 'turn', {'turn': turn})
            try:
                reply, turn_usage = llm.chat(config, messages, tool_specs)
            except llm.AgentError as exc:
                store.add_event(run_id, 'error', {'text': str(exc)})
                _finish(run_id, conversation_id, store.RUN_ERROR, last_text, str(exc),
                        usage_tokens, tool_count)
                return
            if turn_usage:
                usage_tokens.update(turn_usage)

            text = str(reply.get('content') or '').strip()
            if text:
                last_text = text
                store.add_event(run_id, 'assistant', {'text': text})

            calls = _parse_tool_calls(reply.get('tool_calls'))
            if not calls:
                break

            messages.append({
                'role': 'assistant',
                'content': text,
                'tool_calls': reply.get('tool_calls'),
            })

            for call_id, name, arguments in calls:
                if store.is_stop_requested(run_id):
                    stopped_by_user = True
                    break
                store.add_event(run_id, 'tool_start', {
                    'name': name,
                    'arguments': _preview(arguments if arguments is not None else '参数解析失败'),
                })
                try:
                    if arguments is None:
                        raise ValueError('工具参数不是合法的 JSON 对象，请按工具说明重新调用')
                    if bundle and bundle.has(name):
                        content = bundle.call(name, arguments)
                    else:
                        content = tools.text(capabilities.call(
                            name, arguments, skill_names=skill_names, context=tool_context))
                    is_error = False
                except (ValueError, RuntimeError) as exc:
                    content, is_error = str(exc), True
                store.add_event(run_id, 'tool_end', {
                    'name': name,
                    'is_error': is_error,
                    'result': _preview(content),
                })
                messages.append({
                    'role': 'tool',
                    'tool_call_id': call_id,
                    'content': content,
                })
                tool_count += 1
            if stopped_by_user:
                break
        else:
            stop_reason = '已达到最大轮次 {}'.format(MAX_TURNS)
    finally:
        # 03：无论成功、失败还是被停止，都要回收外部工具进程。
        if bundle:
            bundle.close()

    if stopped_by_user:
        # 04：被新消息插队打断的运行不落旧结论，只保留停止事件，避免污染会话顺序。
        current = store.get_run(run_id)
        if current.get('superseded'):
            store.add_event(run_id, 'status', {'text': '已被新消息打断，停止本轮分析'})
            _finish(run_id, conversation_id, store.RUN_STOPPED, '', '', usage_tokens, tool_count)
            return
        store.add_event(run_id, 'status', {'text': '用户已停止本次分析'})
        _finish(run_id, conversation_id, store.RUN_STOPPED, last_text, '', usage_tokens, tool_count)
        return

    # 05：刚好在结束前被新消息插队的运行同样不落旧结论。
    if store.get_run(run_id).get('superseded'):
        store.add_event(run_id, 'status', {'text': '已被新消息打断，停止本轮分析'})
        _finish(run_id, conversation_id, store.RUN_STOPPED, '', '', usage_tokens, tool_count)
        return

    if stop_reason:
        last_text = '{}\n\n（{}，以上为已获得的阶段性结论。）'.format(
            last_text or '暂无结论', stop_reason)
        store.add_event(run_id, 'status', {'text': stop_reason})

    if not last_text:
        last_text = '已完成查询，但未形成结论，可换个问法或缩小范围后重试。'
    store.add_event(run_id, 'status', {'text': '分析结束'})
    _finish(run_id, conversation_id, store.RUN_DONE, last_text, '', usage_tokens, tool_count)
