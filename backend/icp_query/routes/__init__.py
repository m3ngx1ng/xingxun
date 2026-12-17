# -*- coding: utf-8 -*-
"""
路由模块
"""
def setup_routes(app):
    """设置所有路由"""
    from .query_routes import setup_query_routes

    setup_query_routes(app)
