"""공식 CLI를 콘솔 창 없이 실행하고, 시간 초과 시 하위 프로세스까지 정리한다."""

import os
import queue
import shutil
import signal
import subprocess
import threading
import time
from collections.abc import Callable

from . import config


class CliError(Exception):
    """화면과 usage.json에 그대로 보여도 안전한 메시지만 담는다."""


class CliNotFound(CliError):
    pass


def child_env() -> dict[str, str]:
    env = dict(os.environ)
    # API 키가 있으면 Claude Code가 구독 대신 키를 써서 구독 한도를 보여 주지 않는다.
    env.pop("ANTHROPIC_API_KEY", None)
    env.pop("ANTHROPIC_AUTH_TOKEN", None)
    extra = [str(p) for p in config.extra_bin_dirs() if p.is_dir()]
    env["PATH"] = os.pathsep.join([env.get("PATH", ""), *extra])
    return env


def find(name: str) -> str:
    """실행 파일 경로를 찾는다. AI_USAGE_WIDGET_<이름>_BIN으로 직접 지정할 수 있다."""
    override = os.environ.get(f"AI_USAGE_WIDGET_{name.upper()}_BIN")
    path = shutil.which(override or name, path=child_env()["PATH"])
    if not path:
        raise CliNotFound(f"{name} CLI를 찾을 수 없음")
    return path


def popen(name: str, args: list[str], stdin: int) -> subprocess.Popen:
    command = [find(name), *args]
    cwd = config.data_dir()  # 프로젝트 설정의 영향을 받지 않는 중립 폴더
    cwd.mkdir(parents=True, exist_ok=True)
    platform_args: dict = (
        {"creationflags": subprocess.CREATE_NO_WINDOW}
        if config.IS_WINDOWS
        else {"start_new_session": True}
    )
    try:
        return subprocess.Popen(
            command,
            stdin=stdin,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,  # 계정 정보가 섞일 수 있어 읽지 않는다
            encoding="utf-8",
            errors="replace",
            env=child_env(),
            cwd=cwd,
            **platform_args,
        )
    except OSError as exc:
        raise CliError(f"{name} CLI를 실행할 수 없음") from exc


def read_output(proc: subprocess.Popen, read: Callable) -> queue.Queue:
    """표준 출력을 별도 스레드로 읽는다. 출력이 끝나면 None을 넣는다."""
    output: queue.Queue = queue.Queue()

    def pump() -> None:
        try:
            while data := read():
                output.put(data)
        finally:
            output.put(None)

    threading.Thread(target=pump, daemon=True).start()
    return output


def kill_tree(proc: subprocess.Popen) -> None:
    """npm 실행 파일은 실제 프로그램을 자식으로 띄우므로 트리 전체를 종료한다."""
    if config.IS_WINDOWS:
        if proc.poll() is None:
            subprocess.run(
                ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW,
                check=False,
            )
    else:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass  # 이미 끝난 프로세스
    if proc.poll() is None:
        proc.kill()
    proc.wait(timeout=5)


def run(name: str, args: list[str]) -> str:
    """CLI를 한 번 실행하고 표준 출력을 돌려준다."""
    proc = popen(name, args, stdin=subprocess.DEVNULL)
    chunks = read_output(proc, lambda: os.read(proc.stdout.fileno(), 65536))
    try:
        proc.wait(timeout=config.CLI_TIMEOUT_SEC)
    except subprocess.TimeoutExpired:
        raise CliError(f"{name} 응답 시간 초과({config.CLI_TIMEOUT_SEC}초)") from None
    finally:
        kill_tree(proc)
    if proc.returncode != 0:
        raise CliError(f"{name} 실행 실패(종료 코드 {proc.returncode}). 로그인 상태 확인 필요")
    # CLI가 남긴 백그라운드 프로세스가 출력을 붙잡고 있어도 받은 데까지만 읽고 끝낸다.
    output, deadline = [], time.monotonic() + 2
    try:
        while chunk := chunks.get(timeout=max(0.0, deadline - time.monotonic())):
            output.append(chunk)
            if time.monotonic() >= deadline:
                break
    except queue.Empty:
        pass
    return b"".join(output).decode("utf-8", errors="replace")
