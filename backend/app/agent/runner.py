"""Celery 运行入口：把未预期异常收敛为可读的运行失败状态。"""
from app import utils
from app.agent import core, store

logger = utils.get_logger()


def execute_run(run_id):
    try:
        core.run(run_id)
    except Exception as exc:
        # 01：执行循环内部已处理模型与工具错误，这里兜住存储类异常。
        logger.exception('智能体运行异常：%s', run_id)
        try:
            record = store.get_run(run_id)
            store.add_event(run_id, 'error', {'text': '运行异常，请查看平台任务日志'})
            store.finish_run(
                run_id, store.RUN_ERROR,
                output=record.get('output', ''),
                error='运行异常：{}'.format(str(exc)[:300]),
            )
        except Exception:
            logger.exception('智能体运行状态回写失败：%s', run_id)
