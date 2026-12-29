#!/bin/sh
# Runs `rz-workflow coordinator-hook` when the hook's input has the given text in it. This runs on every prompt of every
# session, so Python only starts when there may be something to do.
input=$(cat)
case $input in
    *"$1"*) printf '%s' "$input" | sh "$(dirname "$0")/../bin/rz-workflow" coordinator-hook ;;
esac
