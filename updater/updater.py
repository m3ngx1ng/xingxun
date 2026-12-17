import os
import time
import subprocess
import threading
import re
import hmac
from http.server import HTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse

TOKEN_FILE = "/tmp/xingxun_update_token"
LOG_FILE = "/tmp/xingxun_update.log"
PORT = 8888

update_thread = None
dynamic_progress = {}

class PollingHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        parsed_url = urlparse(self.path)

        if parsed_url.path == "/update/log":
            self.handle_log()
        else:
            self.send_response(404)
            self.end_headers()

    def do_POST(self):
        parsed_url = urlparse(self.path)
        if parsed_url.path == "/update/trigger":
            self.handle_trigger()
        else:
            self.send_response(404)
            self.end_headers()

    def handle_trigger(self):
        global update_thread, dynamic_progress
        token = self.headers.get("X-Update-Token", "")

        if not self.verify_token(token):
            self.send_response(403)
            self.end_headers()
            self.wfile.write(b'{"status": "error", "message": "Invalid token"}')
            return

        # clear log file
        with open(LOG_FILE, 'w') as f:
            f.write("⏳ 正在初始化更新任务...\n")
        
        dynamic_progress.clear()

        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(b'{"status": "ok", "message": "Update triggered"}')

        # Start update in background if not already running
        if update_thread is None or not update_thread.is_alive():
            update_thread = threading.Thread(target=self.run_update_task)
            update_thread.start()

    def handle_log(self):
        token = self.headers.get("X-Update-Token", "")
        if not self.verify_token(token):
            self.send_response(403)
            self.end_headers()
            return

        self.send_response(200)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.end_headers()
        
        content = ""
        if os.path.exists(LOG_FILE):
            with open(LOG_FILE, 'r', encoding='utf-8') as f:
                content = f.read()
        else:
            content = "Waiting for logs...\n"
            
        for layer, prog in dynamic_progress.items():
            content += f"🔄 {layer}: {prog}\n"
            
        self.wfile.write(content.encode('utf-8'))

    def log_append(self, text):
        with open(LOG_FILE, 'a', encoding='utf-8') as f:
            f.write(text + "\n")

    def run_update_task(self):
        try:
            self.log_append("[INFO] ✅ Token 验证成功，后台任务已启动...")
            self.log_append("[INFO] 🛠️ 正在使用服务器当前源码重新构建本地镜像...")
            success = self.run_command(["docker-compose", "build", "--pull"])
            if success:
                self.log_append("[INFO] ✅ 本地镜像构建完成。")
                self.log_append("[INFO] 🚀 开始执行 docker-compose up -d...")
                success = self.run_command(["docker-compose", "up", "-d"])
            if success:
                self.log_append("[DONE] 🎉 系统更新与部署已全部完成！请刷新页面体验新版本。")
            else:
                self.log_append("[ERROR] ❌ 部署命令执行失败，部分服务异常，请仔细检查上述日志！")

            time.sleep(5)
        finally:
            subprocess.run(
                ["docker", "exec", "xingxun-web", "rm", "-f", TOKEN_FILE],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        os._exit(0)

    def run_command(self, cmd):
        global dynamic_progress
        ansi_escape = re.compile(r'\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])')
        
        try:
            env = os.environ.copy()
            
            cwd = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
            process = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
                cwd=cwd,
                env=env
            )
            
            for line in iter(process.stdout.readline, ''):
                line = ansi_escape.sub('', line.strip())
                if not line:
                    continue
                
                if 'Downloading' in line or 'Extracting' in line:
                    parts = line.split(': ', 1)
                    if len(parts) >= 2:
                        dynamic_progress[parts[0]] = parts[1]
                    else:
                        dynamic_progress["_general"] = line
                    continue
                    
                if 'complete' in line.lower():
                    parts = line.split(': ', 1)
                    if len(parts) >= 2 and parts[0] in dynamic_progress:
                        del dynamic_progress[parts[0]]
                        
                self.log_append(line)
                
            process.wait()
            
            if process.returncode != 0:
                self.log_append(f"[ERROR] ⚠️ 脚本执行出错，退出码: {process.returncode}")
                return False
            return True
        except Exception as e:
            self.log_append(f"[ERROR] ❌ 执行异常: {str(e)}")
            return False

    def verify_token(self, provided_token):
        if not provided_token:
            return False
        try:
            result = subprocess.run(["docker", "exec", "xingxun-web", "cat", TOKEN_FILE], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            if result.returncode == 0:
                valid_token = result.stdout.strip()
                return hmac.compare_digest(provided_token, valid_token) and len(valid_token) > 10
        except Exception:
            pass
        return False

if __name__ == "__main__":
    server = HTTPServer(("0.0.0.0", PORT), PollingHandler)
    print(f"Update server started on port {PORT}...")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    server.server_close()
