# 事前承認した日付と台本のみに対し、二人の台詞を各二候補まで収録する。
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$ScriptFile,
    [Parameter(Mandatory)][string]$ExpectedSha256,
    [switch]$Record
)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$day = [DateTimeOffset]::UtcNow.ToOffset([TimeSpan]::FromHours(9)).ToString('yyyyMMdd')
$repo = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '../../..'))
$root = Join-Path $repo '.codex-workspace/verification/shared/listening-daily'
$bytes = [IO.File]::ReadAllBytes((Resolve-Path -LiteralPath $ScriptFile).Path)
$hash = [Convert]::ToHexString([Security.Cryptography.SHA256]::HashData($bytes))
if ($ExpectedSha256 -ne $hash) { throw 'Changed script' }
$episodes = [Text.Encoding]::UTF8.GetString($bytes) | ConvertFrom-Json -NoEnumerate
if ($episodes.Count -ne 1 -or $episodes[0].id -ne "radio-$day") { throw 'Expected the KST episode for today' }

# 全文を確認してから支払い処理に移る。出力先と日付は呼び出し側から変更できない。
$lines = $episodes[0].lines
$voices = @{'美奈'='marin';'蓮'='cedar'}
if ($lines.Count -lt 12 -or $lines.Count -gt 18) { throw 'Daily request limit' }
foreach ($line in $lines) {
    if (!$voices[$line.speaker]) { throw 'Unknown speaker' }
    foreach ($field in 'ja','reading') {
        if ($line.$field -isnot [string] -or $line.$field -cnotmatch '\A[ぁ-んァ-ヿ一-鿿々、。！？「」…ー・]{1,64}\z') {
            throw 'Invalid voice input'
        }
    }
}
if (!$Record) {
    [pscustomobject]@{Day=$day;Sha256=$hash;Candidates=2*$lines.Count;PaidRequests=0}
    return
}

# 承認期間・台本照合後に限り、プロジェクトの鍵をローカルで使用する。
$approval = Get-Content -LiteralPath "$root/approved-days.json" -Raw | ConvertFrom-Json
if ($approval.$day -ne $hash -or $day -ge '20270106') { throw 'Daily approval or model review required' }
$target = Join-Path $root "$day/standard"
[void][IO.Directory]::CreateDirectory($target)
$keyLine = Get-Content -LiteralPath "$repo/CatPjt-TranslaCat-ai/.env" -Encoding utf8 |
    Where-Object { $_ -match '^\s*OPENAI_API_KEY\s*=' } | Select-Object -First 1
$credential = ($keyLine -split '=',2)[1].Trim().Trim('"').Trim("'")
if (!$credential -or $credential.Length -lt 32) { throw 'Project credential unavailable' }
$directives = @(
    '日本語の二人のポッドキャスト。仲の良い友達の顔を見て、相手の言葉を受けてごく自然に話す。落ち着いた普段の声。ナレーション調にしない。指定した短い台詞だけを一度言う。余計な言葉や効果音は入れない。',
    '日本語の気軽な雑談。相手の反応を聞きながら軽やかに、語尾は力を抜いて、ややテンポ良く。小さな驚きや親しさを出す。アナウンス調は避ける。台詞は与えられた部分だけ一度だけ言う。'
)

# 完了ファイルを再送せず、状態が不明な要求は自動再試行しない。
$sent = 0
foreach ($take in 0,1) {
    for ($i=0; $i -lt $lines.Count; $i++) {
        $line = $lines[$i]
        $name = 'line-{0:d2}-{1}' -f $i,$take
        $path = Join-Path $target ($name+'.wav')
        if (Test-Path -LiteralPath $path) {
            if (!(Test-Path -LiteralPath "$path.sent") -or (Get-Content "$path.sent" -Raw) -ne $hash) {
                throw "Incomplete recording $name"
            }
            continue
        }
        if (Test-Path -LiteralPath "$path.pending") { throw "Review prior request $name" }
        $content = if ($take -eq 0) { $line.ja } else { $line.reading }
        if (!$voices[$line.speaker] -or !$content -or $content.Length -gt 64) { throw 'Invalid dialogue' }
        $body = @{
            model='gpt-4o-mini-tts'
            voice=$voices[$line.speaker]
            input=$content
            instructions=$directives[$take]
            response_format='wav'
        } | ConvertTo-Json -Compress

        # 完全な音声だけを保存し、外部の応答本文や認証値はログに出さない。
        if ([DateTimeOffset]::UtcNow.ToOffset([TimeSpan]::FromHours(9)).ToString('yyyyMMdd') -ne $day) {
            throw 'Recording day changed'
        }
        # 同時実行時も同じ台詞を再送できないよう、送信前に枠を確保する。
        $lock = [IO.File]::Open("$path.claim", 'CreateNew', 'Write', 'None')
        $lock.Dispose()
        [IO.File]::WriteAllText("$path.pending",$hash)
        $sent++
        try {
            Invoke-WebRequest -Method Post -Uri 'https://api.openai.com/v1/audio/speech' -MaximumRedirection 0 -MaximumRetryCount 0 -TimeoutSec 85 -ContentType 'application/json; charset=utf-8' -Headers @{Authorization="Bearer $credential"} -Body ([Text.Encoding]::UTF8.GetBytes($body)) -OutFile "$path.part"
        } catch {
            $code = [int]$_.Exception.Response.StatusCode
            Write-Output "Speech API returned status $code at $name"
            exit 24
        }
        $blob = [IO.File]::ReadAllBytes("$path.part")
        if ($blob.Length -lt 3000 -or [Text.Encoding]::ASCII.GetString($blob,0,4) -ne 'RIFF') { throw "Invalid audio $name" }
        [IO.File]::Move("$path.part",$path)
        [IO.File]::Move("$path.pending","$path.sent")
        if ($sent % 20 -eq 0) { Write-Output "Speech recordings $sent" }
    }
}
Write-Output "Complete $sent"
