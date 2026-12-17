import os

from flask import Flask
from flask_restx import Api
from werkzeug.middleware.proxy_fix import ProxyFix

from app import routes
from app.utils import xingxun_update


xingxun_app = Flask(__name__)
xingxun_app.wsgi_app = ProxyFix(xingxun_app.wsgi_app, x_for=1, x_proto=1)
xingxun_app.config['BUNDLE_ERRORS'] = True


authorizations = {
    "ApiKeyAuth": {
        "type": "apiKey",
        "in": "header",
        "name": "Token"
    }
}

api_specs_enabled = os.getenv("XINGXUN_ENABLE_API_DOCS") == "1"
api_doc = "/api/doc" if api_specs_enabled else False

api = Api(xingxun_app, prefix="/api", doc=api_doc, add_specs=api_specs_enabled,
          title='醒巡引擎 API', authorizations=authorizations,
          description='醒巡引擎自动化资产发现与漏洞监控平台', security="ApiKeyAuth", version="2.6.2")

api.add_namespace(routes.task_ns)
api.add_namespace(routes.site_ns)
api.add_namespace(routes.domain_ns)
api.add_namespace(routes.ip_ns)
api.add_namespace(routes.url_ns)
api.add_namespace(routes.user_ns)
api.add_namespace(routes.image_ns)
api.add_namespace(routes.cert_ns)
api.add_namespace(routes.service_ns)
api.add_namespace(routes.fileleak_ns)
api.add_namespace(routes.export_ns)
api.add_namespace(routes.asset_scope_ns)
api.add_namespace(routes.asset_domain_ns)
api.add_namespace(routes.asset_ip_ns)
api.add_namespace(routes.asset_site_ns)
api.add_namespace(routes.scheduler_ns)
api.add_namespace(routes.poc_ns)
api.add_namespace(routes.vuln_ns)
api.add_namespace(routes.batch_export_ns)
api.add_namespace(routes.policy_ns)
api.add_namespace(routes.npoc_service_ns)
api.add_namespace(routes.task_fofa_ns)
api.add_namespace(routes.console_ns)
api.add_namespace(routes.cip_ns)
api.add_namespace(routes.fingerprint_ns)
api.add_namespace(routes.stat_finger_ns)
api.add_namespace(routes.github_task_ns)
api.add_namespace(routes.github_result_ns)
api.add_namespace(routes.github_scheduler_ns)
api.add_namespace(routes.github_monitor_result_ns)
api.add_namespace(routes.task_schedule_ns)
api.add_namespace(routes.nuclei_result_ns)
api.add_namespace(routes.wih_ns)
api.add_namespace(routes.asset_wih_ns)
api.add_namespace(routes.asset_cert_ns)
api.add_namespace(routes.asset_service_ns)
api.add_namespace(routes.asset_fileleak_ns)
api.add_namespace(routes.asset_url_ns)
api.add_namespace(routes.asset_vuln_ns)
api.add_namespace(routes.asset_npoc_service_ns)
api.add_namespace(routes.asset_cip_ns)
api.add_namespace(routes.asset_nuclei_result_ns)
api.add_namespace(routes.asset_stat_finger_ns)
api.add_namespace(routes.dashboard_ns)
api.add_namespace(routes.syslog_ns)
api.add_namespace(routes.dictionary_ns)
api.add_namespace(routes.cdn_dict_ns)
api.add_namespace(routes.system_config_ns)
api.add_namespace(routes.icp_ns)
api.add_namespace(routes.brute_dict_ns)
api.add_namespace(routes.agent_ns)
api.add_namespace(routes.toolbox_ns)

from app.routes.github_threat import github_threat_bp
xingxun_app.register_blueprint(github_threat_bp, url_prefix='/api/github_threat')

# MCP保留独立Bearer鉴权，不能被全局AUTH开关绕过。
from app.mcp import create_blueprint
from mcp_plugin.xingxun_adapter import get_config as get_mcp_config, execute as execute_mcp_tool
xingxun_app.register_blueprint(create_blueprint(get_mcp_config, execute_mcp_tool))

xingxun_update()

if __name__ == '__main__':
    xingxun_app.run(debug=True, port=5003, host="0.0.0.0")
