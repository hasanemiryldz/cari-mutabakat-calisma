# Otomatik Git Eşitleme (Auto-Sync)
# Bu betik proje klasöründeki değişiklikleri izler, 5 saniye bekler ve
# değişiklik varsa otomatik olarak commit + push yapar.
param(
    [int]$IntervalSeconds = 10,
    [string]$Branch = "main"
)

Set-Location $PSScriptRoot
Write-Host "Otomatik Git izleyici başlatıldı ($PSScriptRoot · dal: $Branch). Durdurmak için Ctrl+C." -ForegroundColor Green

while ($true) {
    $status = git status --porcelain 2>$null
    if ($status) {
        Start-Sleep -Seconds 3
        git add -A
        $staged = git diff --cached --name-only 2>$null
        if ($staged) {
            $ts = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
            $count = ($staged | Measure-Object).Count
            git commit -m "Otomatik guncelleme ($count dosya) - $ts" | Out-Null
            $remote = git remote 2>$null
            if ($remote) {
                git push origin $Branch
                if ($LASTEXITCODE -eq 0) {
                    Write-Host "[$ts] $count dosya GitHub'a gönderildi." -ForegroundColor Cyan
                } else {
                    Write-Host "[$ts] Push başarısız oldu; internet veya kimlik doğrulamayı kontrol edin." -ForegroundColor Yellow
                }
            } else {
                Write-Host "[$ts] Yerel commit alındı (henüz remote origin eklenmedi)." -ForegroundColor Yellow
            }
        }
    }
    Start-Sleep -Seconds $IntervalSeconds
}
