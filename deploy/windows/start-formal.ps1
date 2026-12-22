$ErrorActionPreference = 'Stop'

try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch {}

$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$DockerDir = Join-Path $Root 'docker'
$WslDir = Join-Path $Root 'wsl2'
$InstallerUrl = 'https://desktop.docker.com/win/main/amd64/Docker%20Desktop%20Installer.exe'

function Write-Info($msg) {
    Write-Host "[信息] $msg" -ForegroundColor Cyan
}

function Write-Warn($msg) {
    Write-Host "[提示] $msg" -ForegroundColor Yellow
}

function Write-Err($msg) {
    Write-Host "[错误] $msg" -ForegroundColor Red
}

function Pause-Exit($code) {
    Write-Host ""
    Read-Host "按回车键退出" | Out-Null
    exit $code
}

function Find-DockerCli {
    $cmd = Get-Command docker.exe -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    $programFiles = ${env:ProgramFiles}
    $candidates = @(
        (Join-Path $DockerDir 'resources\bin\docker.exe'),
        (Join-Path $programFiles 'Docker\Docker\resources\bin\docker.exe')
    )
    foreach ($c in $candidates) {
        if (Test-Path $c) { return $c }
    }
    return $null
}

function Find-DockerDesktop {
    $programFiles = ${env:ProgramFiles}
    $candidates = @(
        (Join-Path $DockerDir 'Docker Desktop.exe'),
        (Join-Path $programFiles 'Docker\Docker\Docker Desktop.exe')
    )
    foreach ($c in $candidates) {
        if (Test-Path $c) { return $c }
    }
    return $null
}

function Test-DockerRunning($dockerExe) {
    if (-not $dockerExe) { return $false }
    try {
        $null = & $dockerExe info 2>&1
        return ($LASTEXITCODE -eq 0)
    } catch {
        return $false
    }
}

function Test-WslReady {
    $wsl = Get-Command wsl.exe -ErrorAction SilentlyContinue
    if (-not $wsl) { return $false }
    try {
        $null = & wsl.exe --status 2>&1
        return ($LASTEXITCODE -eq 0)
    } catch {
        return $false
    }
}

function Test-WindowsVersion {
    try {
        $os = Get-CimInstance Win32_OperatingSystem -ErrorAction Stop
        $build = [int]$os.BuildNumber
        if ($build -ge 19045) { return $true }
        Write-Warn "当前系统 $($os.Caption) 内部版本 $build，低于 Windows 10 22H2 (19045) 或 Windows 11，Docker Desktop 可能无法安装。"
        return $false
    } catch {
        return $true
    }
}

function Test-VirtualizationEnabled {
    try {
        $cs = Get-CimInstance Win32_ComputerSystem -ErrorAction Stop
        if ($cs.HypervisorPresent) { return $true }
        $cpu = Get-CimInstance Win32_Processor -ErrorAction Stop | Select-Object -First 1
        if ($null -ne $cpu.VirtualizationFirmwareEnabled) {
            return [bool]$cpu.VirtualizationFirmwareEnabled
        }
    } catch {}
    return $null
}

function Update-Wsl2 {
    Write-Info "正在更新 WSL 并检查默认版本为 2..."
    $wsl = Get-Command wsl.exe -ErrorAction SilentlyContinue
    if (-not $wsl) { return }
    & wsl.exe --update 2>&1 | Write-Host
    $updateCode = $LASTEXITCODE
    & wsl.exe --set-default-version 2 2>&1 | Write-Host
    $versionCode = $LASTEXITCODE
    if ($updateCode -eq 0 -and $versionCode -eq 0) {
        Write-Info "WSL 已更新，默认版本为 2。"
        return
    }
    Write-Warn "普通权限更新 WSL 未完成，尝试请求管理员权限执行 wsl --update 和默认版本设置..."
    try {
        $p = Start-Process -FilePath 'powershell.exe' -Verb RunAs -Wait -PassThru `
            -ArgumentList '-NoProfile -ExecutionPolicy Bypass -Command "wsl --update; wsl --set-default-version 2"'
        if ($p.ExitCode -eq 0) {
            Write-Info "WSL 更新完成。"
        } else {
            Write-Warn "WSL 更新返回错误码 $($p.ExitCode)，请手动执行 wsl --update。"
        }
    } catch {
        Write-Warn ("无法自动更新 WSL，请手动以管理员身份执行 wsl --update 和 wsl --set-default-version 2：" + $_.Exception.Message)
    }
}

function Install-Wsl2 {
    Write-Info "将请求管理员权限执行：wsl --install --no-distribution"
    try {
        $p = Start-Process -FilePath 'powershell.exe' -Verb RunAs -Wait -PassThru `
            -ArgumentList '-NoProfile -ExecutionPolicy Bypass -Command "wsl --install --no-distribution"'
        return ($p.ExitCode -eq 0)
    } catch {
        Write-Err ("无法启动管理员 PowerShell：" + $_.Exception.Message)
        return $false
    }
}

function Download-Installer($dest) {
    Write-Info "正在下载 Docker Desktop 安装包（约 500MB，需要联网）..."
    New-Item -ItemType Directory -Force -Path $DockerDir | Out-Null
    if ((Test-Path $dest) -and ((Get-Item $dest).Length -gt 100MB)) {
        Write-Info "已存在完整的 Docker Desktop 安装包，跳过下载。"
        return
    }
    if (Test-Path $dest) { Remove-Item $dest -Force }

    $curl = Get-Command curl.exe -ErrorAction SilentlyContinue
    if ($curl) {
        & curl.exe -L --fail --retry 3 -o $dest $InstallerUrl
        if ($LASTEXITCODE -eq 0 -and (Test-Path $dest) -and ((Get-Item $dest).Length -gt 100MB)) {
            return
        }
    }

    Write-Info "curl 下载未完成，改用 Invoke-WebRequest 重试..."
    $oldProgress = $ProgressPreference
    $ProgressPreference = 'SilentlyContinue'
    try {
        Invoke-WebRequest -Uri $InstallerUrl -OutFile $dest -UseBasicParsing
    } finally {
        $ProgressPreference = $oldProgress
    }
    if (-not (Test-Path $dest) -or ((Get-Item $dest).Length -lt 100MB)) {
        throw "Docker Desktop 安装包下载失败或文件不完整"
    }
}

function Install-DockerDesktop {
    New-Item -ItemType Directory -Force -Path $DockerDir | Out-Null
    New-Item -ItemType Directory -Force -Path $WslDir | Out-Null
    $installer = Join-Path $DockerDir 'Docker Desktop Installer.exe'
    Download-Installer $installer

    Write-Info "正在安装 Docker Desktop..."
    Write-Info "Docker 安装目录：$DockerDir"
    Write-Info "WSL 数据目录：$WslDir"
    $argLine = "install --accept-license --backend=wsl-2 --installation-dir=`"$DockerDir`" --wsl-default-data-root=`"$WslDir`""
    try {
        $p = Start-Process -FilePath $installer -ArgumentList $argLine -Verb RunAs -Wait -PassThru
    } catch {
        throw ("Docker Desktop 安装被取消或失败：" + $_.Exception.Message)
    }
    if ($p -and $p.ExitCode -ne 0) {
        throw ("Docker Desktop 安装返回错误码 " + $p.ExitCode)
    }
}

function Start-DockerDesktopService {
    $exe = Find-DockerDesktop
    if (-not $exe) {
        throw "找不到 Docker Desktop.exe，请确认 Docker Desktop 是否安装完整"
    }
    Write-Info "正在启动 Docker Desktop..."
    Start-Process -FilePath $exe | Out-Null
}

function Wait-DockerRunning($dockerExe, $seconds) {
    $deadline = (Get-Date).AddSeconds($seconds)
    $count = 0
    while ((Get-Date) -lt $deadline) {
        if (Test-DockerRunning $dockerExe) { return $true }
        $count++
        if ($count % 5 -eq 0) { Write-Host "." -NoNewline }
        Start-Sleep -Seconds 2
    }
    Write-Host ""
    return $false
}

function Ensure-Shortcut($shortcutPath) {
    if (Test-Path $shortcutPath) { return }
    try {
        $shell = New-Object -ComObject WScript.Shell
        $shortcut = $shell.CreateShortcut($shortcutPath)
        $shortcut.TargetPath = Join-Path $Root '启动.bat'
        $shortcut.WorkingDirectory = $Root
        $shortcut.Description = 'AI课程学习助手与学习路径推荐系统（正式版）'
        $shortcut.Save()
        Write-Info "已创建快捷方式：$shortcutPath"
    } catch {
        Write-Warn ("创建快捷方式失败：" + $_.Exception.Message)
    }
}

try {
    if ($Root -match '[^\x00-\x7F]') {
        Write-Warn "当前目录包含中文或特殊字符，Docker Desktop/WSL 可能不兼容这类路径；如果安装失败，请把正式版目录移动到纯英文路径后重试。"
    }

    $dockerExe = Find-DockerCli
    $needInstall = $false

    if (-not $dockerExe) {
        Write-Warn "未检测到 Docker Desktop。"
        $answer = Read-Host "是否立即下载并安装 Docker Desktop 到 $DockerDir ？(需要联网和管理员权限) [Y/n]"
        if ($answer -match '^(n|N|no|NO|否)$') {
            Write-Info "已取消安装。"
            Pause-Exit 1
        }

        if (-not (Test-WindowsVersion)) {
            $winAnswer = Read-Host "当前 Windows 版本可能不满足 Docker Desktop 要求，仍要继续吗？[y/N]"
            if ($winAnswer -notmatch '^(y|Y|yes|YES|是)$') {
                Pause-Exit 1
            }
        }

        $virt = Test-VirtualizationEnabled
        if ($virt -eq $false) {
            Write-Err "检测到 BIOS/UEFI 虚拟化可能未开启。请先在 BIOS 中开启 Intel VT-x 或 AMD-V，保存重启后再运行本启动器。"
            Pause-Exit 1
        } elseif ($null -eq $virt) {
            Write-Warn "无法自动确认 BIOS 虚拟化状态；如果 WSL2 启动失败，请检查 BIOS 中是否开启虚拟化。"
        }

        if (-not (Test-WslReady)) {
            Write-Warn "未检测到可用的 WSL2。"
            $wslAnswer = Read-Host "是否自动开启 WSL2？此过程需要管理员权限，完成后需要重启电脑 [Y/n]"
            if ($wslAnswer -notmatch '^(n|N|no|NO|否)$') {
                if (Install-Wsl2) {
                    Write-Info "WSL2 安装命令已执行。请先重启电脑，然后再次双击 启动.bat。"
                    Write-Info "重启后启动器会继续更新 WSL、安装 Docker Desktop 并启动容器。"
                } else {
                    Write-Err "WSL2 自动安装失败，请手动以管理员身份执行 wsl --install --no-distribution。"
                }
            } else {
                Write-Info "已跳过 WSL2 安装，但 Docker Desktop 需要 WSL2 才能运行。"
            }
            Pause-Exit 0
        }

        Update-Wsl2

        try {
            Install-DockerDesktop
        } catch {
            Write-Err $_.Exception.Message
            Write-Info "如果自定义目录安装失败，可以手动安装 Docker Desktop，然后重新双击本启动器。"
            Pause-Exit 1
        }

        $dockerExe = Find-DockerCli
        if (-not $dockerExe) {
            Write-Err "Docker Desktop 已执行安装，但未找到 docker.exe，请重启电脑后再次双击启动器。"
            Pause-Exit 1
        }
        $needInstall = $true
    }

    if (-not (Test-DockerRunning $dockerExe)) {
        try {
            Start-DockerDesktopService
        } catch {
            Write-Err $_.Exception.Message
            Pause-Exit 1
        }
        Write-Info "等待 Docker 引擎启动（最多 180 秒）..."
        if (-not (Wait-DockerRunning $dockerExe 180)) {
            Write-Err "Docker 未在限定时间内就绪。请确认 Docker Desktop 已启动并完成首次许可确认，然后再次双击 启动.bat。"
            Pause-Exit 1
        }
    }

    Set-Location $Root
    $envFile = Join-Path $Root '.env'
    $envExample = Join-Path $Root '.env.example'
    if (-not (Test-Path $envFile) -and (Test-Path $envExample)) {
        $envText = [System.IO.File]::ReadAllText($envExample, [System.Text.Encoding]::UTF8)
        $secret = [guid]::NewGuid().ToString('N') + [guid]::NewGuid().ToString('N')
        $envText = [regex]::Replace($envText, '(?m)^JWT_SECRET=.*$', ('JWT_SECRET=' + $secret))
        $utf8NoBom = New-Object System.Text.UTF8Encoding($false)
        [System.IO.File]::WriteAllText($envFile, $envText, $utf8NoBom)
        Write-Info "已根据 .env.example 生成 .env。"
    }

    Write-Info "正在启动正式版容器（首次构建可能需要几分钟）..."
    & $dockerExe compose up -d --build
    if ($LASTEXITCODE -ne 0) {
        Write-Err "docker compose 启动失败，请查看上方日志。"
        Pause-Exit 1
    }

    Write-Info "等待后端服务就绪..."
    $healthy = $false
    for ($i = 0; $i -lt 60; $i++) {
        try {
            $resp = Invoke-WebRequest -Uri 'http://127.0.0.1:8000/health' -UseBasicParsing -TimeoutSec 2
            if ($resp.StatusCode -eq 200) {
                $healthy = $true
                break
            }
        } catch {}
        Start-Sleep -Seconds 2
    }

    try {
        $desktop = [Environment]::GetFolderPath('Desktop')
        $programs = [Environment]::GetFolderPath('Programs')
        if ($desktop) { Ensure-Shortcut (Join-Path $desktop 'AI课程学习助手.lnk') }
        if ($programs) { Ensure-Shortcut (Join-Path $programs 'AI课程学习助手.lnk') }
    } catch {
        Write-Warn ("创建系统快捷方式失败：" + $_.Exception.Message)
    }

    if ($healthy) {
        Write-Info "启动完成，正在打开 http://localhost:8080"
        Start-Process 'http://localhost:8080'
    } else {
        Write-Warn "后端尚未返回健康状态，请稍候手动打开 http://localhost:8080，或执行 docker compose logs 查看日志。"
    }
    Pause-Exit 0
} catch {
    Write-Err ("启动失败：" + $_.Exception.Message)
    Pause-Exit 1
}
