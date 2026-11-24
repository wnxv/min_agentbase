from agent import Agent

if __name__ == '__main__':
    bot = Agent()
    while True:
        text = input('me：').strip()
        if text in ('exit', 'quit'):
            print('那再见~~~')
            break
        if not text:
            continue
        try:
            reply = bot.chat(text)
        except Exception as exc:
            print(f'出错了：{exc}')
            continue
        print(f'whale：{reply}')
    