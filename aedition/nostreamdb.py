from agent import Agent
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
    