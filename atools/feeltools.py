from datetime import datetime

def gettime():
    return datetime.now().strftime("%Y-%m-%d %H:%M")

FEEL_TOOLS_SCHEMA=[
    {
        "type": "function",
        "function": {
            "name": "gettime",
            "description": "获取当前的日期和时间",
            "parameters": {"type": "object", "properties": {}},
        },
    },
]
FEEL_TOOLS={'gettime':gettime}

if __name__=='__main__':
    print(gettime())