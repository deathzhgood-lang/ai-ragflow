param(
    [string]$CacheDir = "D:\ragagent-runtime\models",
    [string]$Endpoint = "https://hf-mirror.com"
)

$ErrorActionPreference = "Stop"

function Get-ModelFile {
    param(
        [string]$Repo,
        [string]$Commit,
        [string]$File
    )

    $repoFolder = "models--" + $Repo.Replace("/", "--")
    $snapshot = Join-Path $CacheDir "$repoFolder\snapshots\$Commit"
    $target = Join-Path $snapshot $File.Replace("/", "\")
    $partial = "$target.part"
    $parent = Split-Path -Parent $target
    New-Item -ItemType Directory -Force -Path $parent | Out-Null

    if ((Test-Path -LiteralPath $target) -and (Get-Item -LiteralPath $target).Length -gt 0) {
        Write-Host "Already present: $Repo/$File"
        return
    }

    $encodedFile = ($File.Split("/") | ForEach-Object { [uri]::EscapeDataString($_) }) -join "/"
    $url = "$Endpoint/$Repo/resolve/$Commit/$encodedFile"
    Write-Host "Downloading: $Repo/$File"
    & curl.exe -L --fail --retry 8 --retry-delay 3 -C - -o $partial $url
    if ($LASTEXITCODE -ne 0) {
        throw "Download failed: $Repo/$File"
    }
    Move-Item -Force -LiteralPath $partial -Destination $target
}

function Get-ModelSnapshot {
    param(
        [string]$Repo,
        [string]$Commit,
        [string[]]$Files
    )

    $repoFolder = "models--" + $Repo.Replace("/", "--")
    $refFolder = Join-Path $CacheDir "$repoFolder\refs"
    New-Item -ItemType Directory -Force -Path $refFolder | Out-Null
    Set-Content -Encoding ascii -NoNewline -LiteralPath (Join-Path $refFolder "main") -Value $Commit
    foreach ($file in $Files) {
        Get-ModelFile -Repo $Repo -Commit $Commit -File $file
    }
}

Get-ModelSnapshot `
    -Repo "BAAI/bge-m3" `
    -Commit "5617a9f61b028005a4858fdac845db406aefb181" `
    -Files @(
        "1_Pooling/config.json",
        "config.json",
        "config_sentence_transformers.json",
        "modules.json",
        "sentence_bert_config.json",
        "sentencepiece.bpe.model",
        "special_tokens_map.json",
        "tokenizer.json",
        "tokenizer_config.json",
        "pytorch_model.bin"
    )

Get-ModelSnapshot `
    -Repo "BAAI/bge-reranker-v2-m3" `
    -Commit "953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e" `
    -Files @(
        "config.json",
        "model.safetensors",
        "sentencepiece.bpe.model",
        "special_tokens_map.json",
        "tokenizer.json",
        "tokenizer_config.json"
    )

Write-Host "BGE model snapshots are ready in $CacheDir"
