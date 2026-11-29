# The completion of make that offers the test-clear-<name> target of the test goal last run by make in the current
# shell before every other test-clear-<name> target. It wraps the completion function that make had when this file
# was sourced, from ~/.bashrc after every other completion of make.

_zato_make_previous_completion=$(complete -p make 2> /dev/null | sed -n 's/.*-F \([^ ]*\) .*/\1/p')

if [ -z "$_zato_make_previous_completion" ]; then
    _zato_make_previous_completion=_make
fi

# ################################################################################################################################

# The number of the first history entry of this shell, which the first prompt records, after the history file was read
_zato_make_mark_history_start() {
    if [ -z "$_zato_make_history_start" ]; then
        _zato_make_history_start=$HISTCMD
    fi
}

_zato_make_history_start=''
PROMPT_COMMAND+=(_zato_make_mark_history_start)

# ################################################################################################################################

# Prints the last test goal that a make command of this shell was given
_zato_make_last_test_goal() {

    local line word is_make_seen
    local last_goal=''
    local -a words

    while IFS= read -r line; do

        read -r -a words <<< "$line"
        is_make_seen=0

        for word in "${words[@]}"; do

            if [ "$word" = make ]; then
                is_make_seen=1
                continue
            fi

            if [ "$is_make_seen" -eq 1 ]; then
                if [[ "$word" == test-* ]]; then
                    if [[ "$word" != test-clear* ]]; then
                        last_goal="$word"
                    fi
                fi
            fi
        done
    done < <(fc -ln "$_zato_make_history_start" 2> /dev/null)

    echo "$last_goal"
}

# ################################################################################################################################

_zato_make() {

    "$_zato_make_previous_completion" "$@"

    local current_word="${COMP_WORDS[COMP_CWORD]}"
    if [[ "$current_word" != test-clear-* ]]; then
        return
    fi

    if [ ${#COMPREPLY[@]} -eq 0 ]; then
        return
    fi

    local last_goal
    last_goal=$(_zato_make_last_test_goal)

    local first_target="test-clear-${last_goal#test-}"
    local -a targets sorted_targets
    local target

    mapfile -t sorted_targets < <(printf '%s\n' "${COMPREPLY[@]}" | sort)

    # The target of the last goal comes first, when it is among the candidates ..
    for target in "${sorted_targets[@]}"; do
        if [ "$target" = "$first_target" ]; then
            targets+=("$target")
        fi
    done

    # .. followed by every other candidate in alphabetical order.
    for target in "${sorted_targets[@]}"; do
        if [ "$target" != "$first_target" ]; then
            targets+=("$target")
        fi
    done

    COMPREPLY=("${targets[@]}")
    compopt -o nosort
}

complete -F _zato_make make
