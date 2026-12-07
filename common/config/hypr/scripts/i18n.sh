#!/usr/bin/env bash
# Shared gettext bridge. Source from Bash and pass named arguments as key=value.
hx() {
    if [[ -n ${HYPRIXE_I18N_SOURCE:-} ]] && command -v python3 >/dev/null 2>&1; then
        python3 "$HYPRIXE_I18N_SOURCE" text -- "$@"
        return
    fi
    if command -v hyprixe-i18n >/dev/null 2>&1; then
        hyprixe-i18n text -- "$@"
        return
    fi
    local message=$1 pair key value
    shift
    for pair; do
        key="{${pair%%=*}}"
        value=${pair#*=}
        message=${message//"$key"/"$value"}
    done
    printf '%s\n' "$message"
}

hx_count() {
    if command -v hyprixe-i18n >/dev/null 2>&1; then
        hyprixe-i18n plural -- "$@"
    elif [[ $3 == 1 ]]; then
        hx "$1" "seconds=$3"
    else
        hx "$2" "seconds=$3"
    fi
}

# NUL delimits array elements, so Rasi stays a single CLI argument.
hx_rofi() {
    local theme
    if command -v hyprixe-i18n >/dev/null 2>&1 && theme=$(hyprixe-i18n rofi "$1"); then
        printf '%s\0' -theme-str "$theme"
    fi
}
