import os
import sys

# 直接 python nostream/nostreamdb.py 时把项目根加进 sys.path
if not __package__:
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from nostream.agent import Agent

if __name__=='__main__':
    deepu=Agent()
    while True:
        text=input('me：').strip()
        if text in ('exit','quit'):
            print('那再见~~~')
            break
        if not text:
            continue
        try:                 #这个捕获异常也是ai加的，跟agent.py一样，ai喜欢捕获异常吶
            Res=deepu.chat(text)
        except Exception as exc:
            print(f'出错了：{exc}')
            continue
        print(f'deepu：{Res}')
    