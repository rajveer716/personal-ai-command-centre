$ErrorActionPreference = 'Stop'
$RepoName = 'personal-ai-command-centre'
$InitialTag = 'v0.3.0'

function Require-Command([string]$Name) {
    if (-not (Get-Command $Name -ErrorAction SilentlyContinue)) {
        throw "Required command '$Name' was not found. Install Git for Windows and GitHub CLI, then run this script again."
    }
}

try {
    Require-Command 'git'
    Require-Command 'gh'

    $null = gh auth status 2>&1
    if ($LASTEXITCODE -ne 0) {
        Write-Host 'GitHub sign-in is required. Starting GitHub CLI login...' -ForegroundColor Yellow
        gh auth login
        if ($LASTEXITCODE -ne 0) { throw 'GitHub sign-in did not complete.' }
    }

    if (-not (Test-Path '.git')) {
        git init --initial-branch=main
        if ($LASTEXITCODE -ne 0) { throw 'Could not initialize Git repository.' }
    }

    # Ensure private runtime data and local configuration can never enter the public source repo.
    $ignore = @('.env', '.env.*', '!.env.example', '.venv/', 'venv/', 'data/', '.updates/', 'local-config.json', '*.sqlite3', '*.sqlite3-shm', '*.sqlite3-wal', '__pycache__/')
    $gitignorePath = Join-Path (Get-Location) '.gitignore'
    $existing = if (Test-Path $gitignorePath) { Get-Content $gitignorePath } else { @() }
    foreach ($line in $ignore) { if ($existing -notcontains $line) { Add-Content -Path $gitignorePath -Value $line } }

    git add -A
    if ($LASTEXITCODE -ne 0) { throw 'Git could not stage the project files.' }

    git diff --cached --quiet
    if ($LASTEXITCODE -eq 1) {
        git commit -m 'Prepare Personal AI Command Centre v0.3.0 update channel'
        if ($LASTEXITCODE -ne 0) { throw 'Could not create the initial Git commit.' }
    } elseif ($LASTEXITCODE -gt 1) {
        throw 'Could not inspect staged changes.'
    }

    $remote = git remote get-url origin 2>$null
    if ($LASTEXITCODE -eq 0 -and $remote) {
        Write-Host "Using existing origin: $remote" -ForegroundColor Cyan
    } else {
        Write-Host "Creating public GitHub repository: $RepoName" -ForegroundColor Cyan
        gh repo create $RepoName --public --source . --remote origin --push
        if ($LASTEXITCODE -ne 0) { throw 'GitHub repository creation or initial push failed.' }
    }

    git push -u origin main
    if ($LASTEXITCODE -ne 0) { throw 'Could not push the main branch.' }

    $tagExists = git tag --list $InitialTag
    if (-not $tagExists) {
        git tag -a $InitialTag -m 'Personal AI Command Centre v0.3.0'
        if ($LASTEXITCODE -ne 0) { throw 'Could not create initial release tag.' }
    }
    git push origin $InitialTag
    if ($LASTEXITCODE -ne 0) { throw 'Could not push the initial release tag.' }

    $repo = gh repo view --json nameWithOwner --jq .nameWithOwner
    if ($LASTEXITCODE -ne 0 -or -not $repo) { throw 'Could not read the created repository name.' }

    Write-Host ''
    Write-Host 'Update channel source is ready.' -ForegroundColor Green
    Write-Host "Repository: $repo"
    Write-Host 'GitHub Actions is now building the first v0.3.0 release.'
    Write-Host 'When the release appears, open Command Centre > Settings > One-click updates.'
    Write-Host "Enter this exact value: $repo"
    Write-Host 'Choose Save update source, then Check for updates.'
    Write-Host ''
    Write-Host 'Future releases will appear in your dashboard when you press Check for updates.' -ForegroundColor Green
} catch {
    Write-Host "SETUP STOPPED: $($_.Exception.Message)" -ForegroundColor Red
    Write-Host 'No dashboard database or Bionic configuration was modified.' -ForegroundColor Yellow
    exit 1
}
