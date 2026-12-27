# Loaded by ~/.bashrc. This part cannot be Python: only the shell can change what a command does in your terminal.
# Makes `claude` and `copilot` follow the switches set by llm-model-switch.
# The switches are checked on every start, so open terminals follow them at once.
export LLM_MODEL_SWITCH_SHELL=3   # tells llm-model-switch that this terminal has these functions
function claude {
    if [ -e ~/.config/llm-model-switch/state/cli ]; then ~/.config/llm-model-switch/wrapper/llm-model-switch run claude "$@"; else command claude "$@"; fi
}
function copilot {
    if [ -e ~/.config/llm-model-switch/state/copilot ]; then ~/.config/llm-model-switch/wrapper/llm-model-switch run copilot "$@"; else command copilot "$@"; fi
}
