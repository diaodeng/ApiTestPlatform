"""ticket_diag MCP Server 独立入口（供打包态/源码态子进程拉起）。

打包态由 PyInstaller 附加 exe 承载；源码态由 main.py 的
``--ticket-diag-mcp`` 分支进入本入口。stdout 是 MCP JSON-RPC 通道，
任何输出都必须走 stderr。
"""
from services.ticket_diag_mcp.server import main

if __name__ == "__main__":
    main()
