# Chaîne de contrôle locale sous Windows, équivalente à scripts/check.sh (voir ce fichier).
# Prérequis : environnement virtuel activé, Docker Desktop lancé (docker compose up -d db).
# Usage : .\scripts\check.ps1 [-Docker]
param([switch]$Docker)
$ErrorActionPreference = "Stop"
function Step($Name, [scriptblock]$Block) {
  Write-Host "`n==> $Name" -ForegroundColor Yellow
  & $Block
  if ($LASTEXITCODE -ne 0) { Write-Host "ÉCHEC : $Name" -ForegroundColor Red; exit 1 }
}
function With-ProdEnv([scriptblock]$Block) {
  $vars = @{
    DJANGO_SETTINGS_MODULE = "config.settings.prod"
    DJANGO_SECRET_KEY      = "check-local-0123456789abcdefghijklmnopqrstuvwxyz-ABCDEFGHIJ"
    DJANGO_ALLOWED_HOSTS   = "sbtransak.example"
    DJANGO_ADMIN_URL       = "check-admin/"
    EMAIL_HOST             = "smtp.example"
    SITE_URL               = "https://sbtransak.example"
    FIELD_ENCRYPTION_KEYS  = "1:Y2ktb25seS1ub3QtYS1yZWFsLWtleS0zMmJ5dGVzISE="
  }
  $saved = @{}
  foreach ($k in $vars.Keys) { $saved[$k] = [Environment]::GetEnvironmentVariable($k); Set-Item "env:$k" $vars[$k] }
  try { & $Block } finally {
    foreach ($k in $vars.Keys) { if ($null -eq $saved[$k]) { Remove-Item "env:$k" -ErrorAction SilentlyContinue } else { Set-Item "env:$k" $saved[$k] } }
  }
}

Step "Ruff (lint)"                { ruff check . }
Step "Ruff (format)"              { ruff format --check . }
Step "Frontières entre modules"   { lint-imports }
Step "Migrations à jour"          { $env:DJANGO_SETTINGS_MODULE = "config.settings.test"; python manage.py makemigrations --check --dry-run; Remove-Item env:DJANGO_SETTINGS_MODULE }
Step "Tests (PostgreSQL)"         { pytest }
Step "Contrôles de déploiement"   { With-ProdEnv { python manage.py check --deploy --fail-level WARNING } }
Step "Statiques de production"    { With-ProdEnv { python manage.py collectstatic --noinput --clear | Out-Null } }
Step "CSS à jour (Tailwind)"      { .\scripts\tailwind.ps1 | Out-Null; git diff --exit-code static/css/app.css }
Step "Audit des dépendances"      { pip-audit --require-hashes --disable-pip -r requirements/base.lock }
if ($Docker) { Step "Image Docker" { docker build -t sbtransak:check . } }
Write-Host "`nTous les contrôles sont passés." -ForegroundColor Green
