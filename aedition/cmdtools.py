"""命令执行工具，供 agent.py 的 function calling 调用。
1. 每次调用 = 全新子进程，无状态；cwd 不跨调用保留，所以提供 workdir 参数
   （对应 DSH "pass workdir instead of using cd"）。
2. stdout/stderr 分开采集并合并回传，附带退出码；非零退出码要原样报告，
   让模型自己判断失败原因，而不是工具替它吞掉。
3. 输出截断：只保留头尾、完整落盘到临时文件并报告路径
   （对应 DSH "long output is truncated to its tail; full output saved to a file"）。
4. 超时保护：到期杀进程，返回明确提示而不是无限挂起。
5. 高危命令闸门：命中破坏性模式时不执行，返回一段要求确认的文字——
   模型必须先向用户说明「做什么·为什么·影响什么」，拿到肯定回复后带
   confirmed=True 重试（对应 AGENTS.md 的高危命令纪律 + DSH 审批策略）。
6. 观察记账联动：命令可能改工作区里的文件，执行后把工作区文件指纹
   与 observed-state 对比，把变动清单附在结果里——这样模型对"命令动过
   哪些文件"有感知，也让后续 write/replace 的版本守卫能识别外部改动
   （对应 DSH fs-observation-policy 的 present/absent 记账思想）。

安全措施汇总：
- 默认 cwd 锁定 ROOT，workdir 越界拒绝。
- 高危模式拦截（rm -rf /、git reset --hard、DROP TABLE 等）。
- 禁止读取敏感文件的命令形态（cat .env 这类靠提示约束，硬拦截见 DENY_PATTERNS）。
"""
import functools
import hashlib
import logging
import os
import re
import shutil
import shlex
import subprocess
import tempfile
import threading
import time

logger = logging.getLogger(__name__)

ROOT = os.path.realpath(
    os.environ.get('AGENT_WORKSPACE')
    or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
)

MAX_OUTPUT_BYTES = 60 * 1024        # 超过则截断为头+尾
KEEP_HEAD_BYTES = 8 * 1024          # 截断时保留头部
KEEP_TAIL_BYTES = 48 * 1024         # 截断时保留尾部（最近的信息更有价值）
DEFAULT_TIMEOUT = 120               # 秒
MAX_TIMEOUT = 600                   # 上限，防模型给个巨大值挂死会话
TRUNCATION_DIR = os.path.join(tempfile.gettempdir(), 'agent-cmd-output')

IS_WINDOWS = os.name == 'nt'

# ---------------------------------------------------------------------------
# 高危命令闸门（对应 AGENTS.md 的硬性清单，可按项目增删）
# ---------------------------------------------------------------------------
HIGH_RISK_PATTERNS = [
    r'\brm\s+(-[a-z]*[rf][a-z]*\s+)+',                 # rm -rf / rm -r / rm -f
    r'\bRemove-Item\b.*-Recurse',                       # PowerShell 递归删
    r'\bdel\s+/[sq]',                                   # cmd del /s /q
    r'\bgit\s+(reset\s+--hard|clean\s+-[fd]|push\s+.*--force|branch\s+-D|stash)',
    r'\bgit\s+checkout\s+--|\bgit\s+restore\b',
    r'\bDROP\s+(TABLE|DATABASE)\b|\bTRUNCATE\s+TABLE\b|\bDELETE\s+FROM\b(?!\s+WHERE)',
    r'\bmkfs\b|\bdd\s+if=',
    r'>\s*/etc/passwd|format\s+[a-z]:',
]

# 直接拒绝、连确认都不给过的（对应 DSH skill 的"恶意行为拒绝"）
DENY_PATTERNS = [
    r':\(\)\s*\{\s*:\|:&\s*\}\s*;:',                    # fork bomb
    r'\brm\s+(-[a-z]*\s+)*/(\s|$)',                     # rm -rf /
    r'\bcurl\b.*\|\s*(ba)?sh|\bwget\b.*\|\s*(ba)?sh',   # curl | sh 管道执行
]

_HIGH_RISK_RE = [re.compile(p, re.IGNORECASE) for p in HIGH_RISK_PATTERNS]
_DENY_RE = [re.compile(p, re.IGNORECASE) for p in DENY_PATTERNS]


class ToolError(Exception):
    """沿用 filetools 的错误约定：异常最终转成文字返回给模型。"""


def _guard(func):
    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        try:
            return func(*args, **kwargs)
        except ToolError as exc:
            return f'错误：{exc}'
        except OSError as exc:
            return f'错误：{exc}'
        except (TypeError, ValueError) as exc:
            return f'错误：参数不正确（{exc}）'
    return wrapper


# ---------------------------------------------------------------------------
# 观察记账（与 filetools.py 联动；filetools 侧需要在 read_file 成功后
# 调用 record_observation(path)，本模块据此检测命令造成的外部改动）
# ---------------------------------------------------------------------------
_observed_lock = threading.Lock()
_observed_paths = set()          # read_file 读过的绝对路径


def record_observation(path):
    """供 filetools.read_file 调用：登记"这个文件被模型看过了"。"""
    with _observed_lock:
        _observed_paths.add(os.path.realpath(str(path)))


def _snapshot(paths):
    """对一组已知路径取轻量指纹（size+mtime_ns），用于 diff 出外部改动。"""
    snap = {}
    for p in paths:
        try:
            st = os.stat(p)
            snap[p] = (st.st_size, st.st_mtime_ns)
        except OSError:
            snap[p] = None      # 已不存在
    return snap


def _diff_observations(before, after):
    changed, removed = [], []
    for p, fp in after.items():
        old = before.get(p)
        if fp is None:
            removed.append(_rel(p))
        elif old is not None and old != fp:
            changed.append(_rel(p))
    return changed, removed


def _rel(path):
    try:
        return os.path.relpath(path, ROOT).replace(os.sep, '/')
    except ValueError:
        return path.replace(os.sep, '/')


# ---------------------------------------------------------------------------
# 输出处理
# ---------------------------------------------------------------------------
def _decode(data):
    """Windows 控制台常见 GBK，先试 UTF-8 再退 GBK 再 replace。"""
    for enc in ('utf-8', 'gbk'):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode('utf-8', errors='replace')


def _truncate(text_bytes, label):
    """超长输出：保留头尾，完整内容落盘，报告路径。"""
    if len(text_bytes) <= MAX_OUTPUT_BYTES:
        return _decode(text_bytes), False
    head = _decode(text_bytes[:KEEP_HEAD_BYTES])
    tail = _decode(text_bytes[-KEEP_TAIL_BYTES:])
    os.makedirs(TRUNCATION_DIR, exist_ok=True)
    full_path = os.path.join(
        TRUNCATION_DIR, f'output_{int(time.time() * 1000)}_{label}.txt')
    with open(full_path, 'wb') as f:
        f.write(text_bytes)
    omitted = len(text_bytes) - KEEP_HEAD_BYTES - KEEP_TAIL_BYTES
    notice = (f'\n…（{label} 过长：省略中间 {omitted} 字节。'
              f'完整输出已保存到 {full_path}，可用 read_file 查看）…\n')
    return head + notice + tail, True


# ---------------------------------------------------------------------------
# 进程执行（带超时，跨平台）
# ---------------------------------------------------------------------------
def _run_process(argv, cwd, timeout):
    kwargs = {}
    if IS_WINDOWS:
        # 新进程组 + 独立控制台：Ctrl+C / CTRL_CLOSE 不波及子进程，
        # proc.kill() 走 TerminateProcess，可靠且不需要 shell=True
        kwargs['creationflags'] = subprocess.CREATE_NEW_PROCESS_GROUP | subprocess.CREATE_NEW_CONSOLE
    else:
        kwargs['start_new_session'] = True
    proc = subprocess.Popen(
        argv,
        cwd=cwd,
        stdin=subprocess.DEVNULL,       # 防交互式命令卡死等输入
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,       # 合并交错顺序，贴近终端真实输出
        **kwargs,
    )
    timed_out = False
    try:
        out, _ = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        timed_out = True
        proc.kill()
        out, _ = proc.communicate()
    return proc.returncode, out or b'', timed_out


def _shell_argv(command):
    if IS_WINDOWS:
        # 优先 pwsh（PowerShell 7，支持 && / || / 三元）；没有则退到
        # Windows PowerShell 5.1（此时应改用 ';' 串联命令，schema 已提示）。
        # -NoProfile 加快启动；-NonInteractive 防弹提示。
        for exe in ('pwsh.exe', 'powershell.exe'):
            found = shutil.which(exe)
            if found:
                return [found, '-NoProfile', '-NonInteractive', '-Command', command]
        raise ToolError('找不到 pwsh/powershell，无法执行命令')
    return ['/bin/sh', '-c', command]


# ---------------------------------------------------------------------------
# 主工具
# ---------------------------------------------------------------------------
@_guard
def run_command(command, description='', workdir='.', timeout=DEFAULT_TIMEOUT,
                confirmed=False):
    """执行一条 shell 命令并返回输出。

    每次调用都是独立进程：变量、当前目录、后台任务都不跨调用保留。
    需要指定目录请用 workdir 参数，不要依赖上一条命令里的 cd。
    """
    command = str(command or '').strip()
    if not command:
        raise ToolError('command 不能为空')

    desc = str(description or '').strip()

    # --- 硬拒绝：无论如何不执行 ---
    for rx in _DENY_RE:
        if rx.search(command):
            logger.warning('拒绝执行危险命令：%s', command[:120])
            raise ToolError(f'该命令被安全策略直接拒绝（匹配危险模式：{rx.pattern}），不会执行')

    # --- 高危闸门：未确认则返回指令而非执行 ---
    hit = next((rx.pattern for rx in _HIGH_RISK_RE if rx.search(command)), None)
    if hit and not confirmed:
        logger.warning('高危命令待确认：%s', command[:120])
        return (
            f'[需要确认] 检测到高危命令（匹配：{hit}）。\n'
            f'命令：{command}\n'
            f'请先向用户说明：接下来要做什么·为什么·影响什么，'
            f'等用户明确回复确认后，再以 confirmed=true 重新调用本工具。'
        )

    # --- 工作目录校验 ---
    wd = str(workdir or '.').strip() or '.'
    target_cwd = os.path.realpath(wd if os.path.isabs(wd) else os.path.join(ROOT, wd))
    root_n = os.path.normcase(ROOT)
    tgt_n = os.path.normcase(target_cwd)
    if tgt_n != root_n and not tgt_n.startswith(root_n + os.sep):
        raise ToolError(f'workdir 越界：{target_cwd} 不在工作目录 {ROOT} 内')
    if not os.path.isdir(target_cwd):
        raise ToolError(f'不是目录：{_rel(target_cwd)}')

    try:
        t = min(max(float(timeout), 1), MAX_TIMEOUT)
    except (TypeError, ValueError):
        t = DEFAULT_TIMEOUT

    # --- 观察记账快照（仅当 filetools 已集成 record_observation 时有意义）---
    with _observed_lock:
        watched = set(_observed_paths)
    before = _snapshot(watched) if watched else {}

    # --- 执行 ---
    argv = _shell_argv(command)
    logger.info('执行命令%s：%s', f'（{desc}）' if desc else '', command[:200])
    code, raw_out, timed_out = _run_process(argv, target_cwd, t)

    text, was_truncated = _truncate(raw_out, 'stdout')

    # --- 外部改动 diff ---
    note = ''
    if before:
        after = _snapshot(watched)
        changed, removed = _diff_observations(before, after)
        bits = []
        if changed:
            bits.append(f'修改：{"、".join(changed)}')
        if removed:
            bits.append(f'删除：{"、".join(removed)}')
        if bits:
            note = '\n[注意] 本次命令改变了以下此前读取过的文件：' + '；'.join(bits) + \
                   '。如需再次编辑它们，请先 read_file 刷新内容。'

    # --- 结果格式化 ---
    lines = []
    if timed_out:
        lines.append(f'[超时] 命令在 {t:.0f} 秒后被终止，以上为其已产生的输出。')
    if code != 0:
        lines.append(f'[exit code: {code}]')
    if was_truncated:
        lines.append('[输出已截断，见上方保存路径]')
    body = text.rstrip('\n') if text.strip() else '(无输出)'
    lines.append(body)
    if note:
        lines.append(note)
    result = '\n'.join(lines)

    # 控制整体返回体积：note 必须保住，正文再裁一次
    if len(result.encode('utf-8')) > MAX_OUTPUT_BYTES * 2:
        keep = MAX_OUTPUT_BYTES * 2 - len(note.encode('utf-8')) - 200
        result = result[:keep].rstrip() + '\n…（结果过长，尾部已省略）…' + note

    return result


RUN_COMMAND_SCHEMA = {
    'type': 'function',
    'function': {
        'name': 'run_command',
        'description': (
            '执行一条 shell 命令（Windows 走 powershell -Command，Linux/macOS 走 sh -c），'
            '返回合并的 stdout/stderr 和退出码。每次调用都是独立进程：变量、cd、'
            '后台任务都不跨调用保留，需要指定目录用 workdir。长输出会截断并把全文'
            '存到临时文件。高危命令（rm -rf、git reset --hard、DROP TABLE 等）首次'
            '调用不会执行，而是返回确认要求——先向用户解释并获得同意，再带 confirmed=true 重试。'
        ),
        'parameters': {
            'type': 'object',
            'properties': {
                'command': {'type': 'string', 'description': '要执行的命令'},
                'description': {'type': 'string', 'description': '5-10 词说明这条命令在做什么，用于展示'},
                'workdir': {'type': 'string',
                            'description': f'工作目录，相对项目根解析，必须在 {ROOT} 内；默认 .'},
                'timeout': {'type': 'number', 'description': f'超时秒数，默认 {DEFAULT_TIMEOUT}，上限 {MAX_TIMEOUT}'},
                'confirmed': {'type': 'boolean',
                              'description': '用户已明确确认高危命令时传 true；普通命令无需'},
            },
            'required': ['command'],
        },
    },
}

CMD_TOOLS = {'run_command': run_command}
CMD_TOOLS_SCHEMA = [RUN_COMMAND_SCHEMA]


if __name__ == '__main__':
    # 冒烟测试：python cmdtools.py
    logging.basicConfig(level=logging.INFO)
    print(run_command('echo hello && dir', description='smoke test',
                      workdir='.'))
    print('-' * 40)
    print(run_command('rm -rf important_data', description='should be gated'))
    print('-' * 40)
    print(run_command(':(){ :|:& };:', description='should be denied'))
