param(
    [string]$Tag = 'heagent-sandbox:3.11-gates',
    [string]$Base = 'heagent-sandbox:3.11',
    [switch]$Force
)

# ============================================================
# 构建 HeAgent 沙箱「门禁」派生镜像（默认标签 heagent-sandbox:3.11-gates）
# 场景：容器沙箱里要能跑 pytest / ruff / mypy，而不是每次都回宿主跑。
#       基础镜像刻意只装 git + ca-certificates、容器固定 --network=none
#       ⇒ 依赖只能在**构建期**固化进镜像（运行期仍无网，隔离语义不变）。
# 前提：Docker daemon 可用；基础镜像 heagent-sandbox:3.11 已存在（先用
#       docker/sandbox/Dockerfile 构建，本脚本不代建，避免隐式耦合两套 Dockerfile）。
# 只在宿主执行：容器内既无 docker CLI 也无 socket，跑不了构建。
# 用法：powershell -ExecutionPolicy Bypass -File scripts\build_sandbox_gates.ps1
#       ... -Force                 无条件重建
#       ... -Tag name:tag          换标签
#       ... -Base name:tag         换基础镜像
# 幂等：镜像 label 里记着构建时的 requirements.lock 摘要——摘要一致即跳过，不一致
#       （lock 改过 / 老镜像没有该 label）**自动重建**，不让「镜像测的版本」与 lock 静默分叉。
# 退出码：0 = 镜像就绪；1 = 前置条件或构建失败；2 = 自检失败（镜像里缺门禁工具）。
# 完成后：.env 写 SANDBOX_DOCKER_IMAGE=<Tag>，并清空 SANDBOX_DOCKER_DIGEST，重启 heagent 进程。
# 编码：本文件是 **UTF-8 with BOM**——Windows PowerShell 5.1 把无 BOM 的文件按 ANSI（CP936）
#       解码，中文提示会变乱码；param() 也刻意放在第 1 行，前面不留任何东西。
# ============================================================

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$dockerfile = Join-Path $root 'docker/sandbox/Dockerfile.gates'
$lock = Join-Path $root 'requirements.lock'

# 失败路径统一走这里：`Write-Error` 在 $ErrorActionPreference='Stop' 下是**终止性**错误，
# 会把紧随其后的 `exit N` 变成死代码（所有失败都退 1，且提示是异常块而非一句话）。
function Stop-Gates {
    param([string]$Message, [int]$Code)
    Write-Host "错误：$Message" -ForegroundColor Red
    exit $Code
}

if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    Stop-Gates 'docker 命令不在 PATH 上：请装 Docker Desktop，或把它加进 PATH' 1
}
if (-not (Test-Path $dockerfile)) { Stop-Gates "找不到 Dockerfile.gates：$dockerfile" 1 }
if (-not (Test-Path $lock)) { Stop-Gates "找不到 requirements.lock（仓库根 = $root）" 1 }

# 0. daemon 可用（不可用时报错要指向重启 Docker，而不是让 docker build 自己抛一长串）
docker version --format '{{.Server.Version}}' | Out-Null
if ($LASTEXITCODE -ne 0) { Stop-Gates 'Docker daemon 不可用：请先启动 Docker Desktop' 1 }

# 1. 基础镜像必须先存在
docker image inspect $Base | Out-Null
if ($LASTEXITCODE -ne 0) {
    Stop-Gates "基础镜像 $Base 不存在：先执行 docker build -t $Base -f docker/sandbox/Dockerfile docker/sandbox" 1
}

# 2. 幂等 + 防静默分叉：比对镜像 label 里的 lock 摘要（只查 tag 存在会让两者各自漂移）
$lockHash = (Get-FileHash -Algorithm SHA256 -Path $lock).Hash.ToLower()
$lockShort = $lockHash.Substring(0, 12)
$needBuild = $true
$reason = 'tag 不存在'

if ($Force) {
    $reason = '-Force 强制重建'
} else {
    docker image inspect $Tag | Out-Null
    if ($LASTEXITCODE -eq 0) {
        $imageHash = ''
        # 取整个 Config 再解析：直接 `{{index .Config.Labels "k"}}` 在 Labels 为 null 时会模板报错。
        $configJson = docker image inspect --format '{{json .Config}}' $Tag
        if ($LASTEXITCODE -eq 0 -and $configJson) {
            $config = $configJson | ConvertFrom-Json
            if ($config.Labels) { $imageHash = ([string]$config.Labels.'heagent.requirements.sha256').Trim().ToLower() }
        }
        if ($imageHash -eq $lockHash) {
            $needBuild = $false
        } elseif ($imageHash) {
            $reason = "requirements.lock 与镜像不一致（镜像 $($imageHash.Substring(0, 12))… / 当前 lock ${lockShort}…）"
        } else {
            $reason = "镜像里没有 lock 摘要 label（老版本构建），当前 lock ${lockShort}…"
        }
    }
}

if ($needBuild) {
    Write-Host "构建 $Tag（原因：$reason）"
    docker build -f $dockerfile --build-arg "BASE=$Base" --build-arg "LOCK_SHA=$lockHash" -t $Tag $root
    if ($LASTEXITCODE -ne 0) { Stop-Gates '构建失败' 1 }
} else {
    Write-Host "镜像 $Tag 已是最新（lock 摘要 $lockShort…），跳过构建"
}

# 3. 自检：① 门禁工具真的在镜像里；② 挂载工作区后 `import heagent` 通（PYTHONPATH + -w 的那一半设计）。
#    两步都在 --network=none 下跑，与运行期同姿态。
docker run --rm --network=none $Tag sh -c 'python -m pytest --version && ruff --version && mypy --version && mkdocs --version'
if ($LASTEXITCODE -ne 0) { Stop-Gates '自检失败：镜像内缺少门禁工具' 2 }

docker run --rm --network=none -v "${root}:/workspace" -w /workspace $Tag python -c "import heagent, sys; print('import heagent OK:', heagent.__version__, sys.version.split()[0])"
if ($LASTEXITCODE -ne 0) { Stop-Gates '自检失败：挂载工作区后 import heagent 不通（检查 PYTHONPATH=/workspace/src）' 2 }

Write-Host ''
Write-Host "完成：$Tag"
Write-Host '切换（.env，改完重启 heagent 进程才生效）：'
Write-Host "  SANDBOX_DOCKER_IMAGE=$Tag"
Write-Host '  若设了 SANDBOX_DOCKER_DIGEST，清空它（digest 钉的是旧镜像）'
exit 0
