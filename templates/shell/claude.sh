# claude --coordinate <repo>: open the Task Coordinator in a new tab and become the Lane Coordinator here.
claude() {
    if [ "$1" = "--coordinate" ]; then
        shift
        '{{PYTHON}}' '{{LAUNCHER}}' "$@"
    else
        command claude "$@"
    fi
}
