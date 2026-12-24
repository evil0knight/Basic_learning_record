# 仅上传基础库，推送成功后由 Basic 模块处理公开博客通知。
# 运行：powershell -NoProfile -ExecutionPolicy Bypass -File .\.github\upload.ps1
# 可选：-DryRun 只预览；-Message "更新学习笔记" 自定义提交说明。
[CmdletBinding()]
param(
    [string]$Message = ('同步笔记 {0}' -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss')),
    [switch]$DryRun
)

$ErrorActionPreference = 'Stop'
Import-Module (Join-Path $PSScriptRoot 'upload/Network.psm1') -DisableNameChecking
Import-Module (Join-Path $PSScriptRoot 'upload/Git.psm1') -DisableNameChecking
Import-Module (Join-Path $PSScriptRoot 'upload/Basic.psm1') -DisableNameChecking

if ([string]::IsNullOrWhiteSpace($Message)) { Write-Host '提交说明不能为空。'; exit 1 }

# 第一步 / Network.psm1：检查代理出口并准备 SSH 连接参数。
# DryRun 只做本地预览，因此跳过网络检查和后面的上传。
$transport = $null
if (-not $DryRun) {
    try { $transport = Initialize-UploadNetwork }
    catch { Write-Host "网络检查失败：$($_.Exception.Message)"; exit 1 }
}

$workspaceRoot = Split-Path $PSScriptRoot -Parent
$name = Split-Path $workspaceRoot -Leaf
try {
    $state = Get-UploadRepositoryState $workspaceRoot 'git@github.com:evil0knight/Basic_learning_record.git'
    $blogPending = Test-BasicBlogPending $workspaceRoot
    if ($state.Pending -or $blogPending) {
        Write-Host "[$name] 待处理；本地缓存显示未推送提交：$($state.Ahead)"
        if (-not $state.RemoteKnown) { Write-Host '尚无远程 main 缓存，需要联网核实。' }
        if ($state.Status) { Write-Host $state.Status }
        if ($blogPending) { Write-Host '存在待补发的公开博客更新通知。' }
    }
    else { Write-Host "[$name] 无本地更新，跳过。" }
}
catch { Write-Host "[$name] 检查失败：$($_.Exception.Message)"; exit 1 }

if ($DryRun) { Write-Host '预览结束：未联网、暂存、提交或推送。'; exit 0 }
if ($state.Pending -or $blogPending) {
    try { Invoke-BasicUpload $state $Message $transport }
    catch { Write-Host "[$name] 上传失败：$($_.Exception.Message)"; exit 1 }
}
exit 0
