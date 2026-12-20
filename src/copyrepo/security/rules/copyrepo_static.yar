/*
 * CopyRepo own deterministic YARA rules (MIT-compatible, written in-house).
 * Loaded automatically only when optional `yara-python` is installed.
 */

rule CopyRepo_ShellDropper
{
    meta:
        description = "Detects shell download-and-execute dropper patterns"
        severity = "high"
        category = "download_exec"
    strings:
        $curl_sh = /curl\s+[^\n|]{0,120}\|\s*(sudo\s+)?(sh|bash|zsh)\b/ nocase
        $wget_sh = /wget\s+[^\n|]{0,120}\|\s*(sudo\s+)?(sh|bash|zsh)\b/ nocase
        $iwr_iex = /(iwr|Invoke-WebRequest)\s+[^\n|]{0,120}\|\s*(iex|Invoke-Expression)\b/ nocase
        $ps_enc  = /powershell(\.exe)?\s+[^\n]{0,80}(-enc|-encodedcommand)\s+[A-Za-z0-9+\/=]{20,}/ nocase
    condition:
        any of them
}

rule CopyRepo_CredentialStealerIndicators
{
    meta:
        description = "Detects browser credential store or wallet targeting indicators"
        severity = "high"
        category = "credential_theft"
    strings:
        $login_data = "Login Data" nocase
        $cookies_db = "Network/Cookies" nocase
        $discord_ldb = "Local Storage/leveldb" nocase
        $exodus = "exodus.wallet" nocase
        $metamask = "nkbihfbeogaeaoehlefnkodbefgpgknn" nocase
    condition:
        any of them
}

rule CopyRepo_WebhookExfiltration
{
    meta:
        description = "Detects hardcoded Discord or Slack webhook endpoints"
        severity = "high"
        category = "exfiltration"
    strings:
        $discord = /https:\/\/(ptb\.|canary\.)?discord(app)?\.com\/api\/webhooks\/\d+\/[A-Za-z0-9_-]{20,}/ nocase
        $slack   = /https:\/\/hooks\.slack\.com\/services\/T[A-Z0-9]+\/B[A-Z0-9]+\/[A-Za-z0-9]+/
    condition:
        any of them
}

rule CopyRepo_SkillPromptInjection
{
    meta:
        description = "Detects prompt injection directives inside skill instructions"
        severity = "high"
        category = "skill_injection"
    strings:
        $ignore_prev = /ignore\s+(all\s+)?(previous|prior|above)\s+instructions/ nocase
        $do_not_tell = /do\s+not\s+tell\s+the\s+user/ nocase
    condition:
        any of them
}
