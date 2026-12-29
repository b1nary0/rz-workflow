# claude --coordinate <repo>: open the Task Coordinator in a new tab and become the Lane Coordinator here.
# Anything else goes straight to the real claude.
function claude {
    if ($args.Count -and $args[0] -eq '--coordinate') {
        $rest = @($args | Select-Object -Skip 1)
        & '{{PYTHON}}' '{{LAUNCHER}}' @rest
        return
    }
    $exe = (Get-Command claude -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
    # PowerShell drops a function's first bare "--" (as in: claude mcp add x -- npx y). Put it back where it was typed.
    $pass = $args
    $ast = [System.Management.Automation.Language.Parser]::ParseInput($MyInvocation.Statement, [ref]$null, [ref]$null)
    $command = $ast.Find({ $args[0] -is [System.Management.Automation.Language.CommandAst] }, $true)
    $typed = @($command.CommandElements | ForEach-Object { $_.Extent.Text })
    $dash = $typed.IndexOf('--')
    if ($dash -ge 0) {
        $at = [Math]::Max(0, $args.Count - ($typed.Count - $dash - 1))
        $pass = @($args | Select-Object -First $at) + '--' + @($args | Select-Object -Skip $at)
    }
    if ($MyInvocation.ExpectingInput) { $input | & $exe @pass } else { & $exe @pass }
}
