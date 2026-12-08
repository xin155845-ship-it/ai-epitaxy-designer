import argparse
import threading
import time
import urllib.request
import webbrowser
import uvicorn

URL='http://127.0.0.1:8765'
def ready():
    try:
        with urllib.request.urlopen(URL+'/api/capabilities',timeout=1) as r:
            return r.status==200 and 'vision_available' in r.read().decode()
    except Exception: return False

def launch():
    parser=argparse.ArgumentParser(description='AI Epitaxy Designer 本地工作台')
    parser.add_argument('--no-browser',action='store_true');args=parser.parse_args()
    if ready():
        print('工作台已运行：'+URL)
        if not args.no_browser: webbrowser.open(URL)
        return
    if not args.no_browser:
        def browser():
            for _ in range(100):
                if ready(): webbrowser.open(URL);return
                time.sleep(.2)
        threading.Thread(target=browser,daemon=True).start()
    print('工作台地址：'+URL+'；停止服务请按Ctrl+C。')
    uvicorn.run('backend.app.main:app',host='127.0.0.1',port=8765,log_level='info',access_log=False)
if __name__=='__main__': launch()
