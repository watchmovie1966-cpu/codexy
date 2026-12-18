"""Locate the root command without mistaking option values for commands."""

MANAGEMENT = {"login", "logout", "mcp", "features", "completion", "app-server", "debug", "cloud", "update"}
VALUE_OPTIONS = {"-c", "--config", "--enable", "--disable", "-C", "--cd", "-m", "--model",
    "-p", "--profile", "-s", "--sandbox", "-a", "--ask-for-approval", "-i", "--image", "--local-provider", "--add-dir", "--env"}


def is_management_command(arguments: list[str]) -> bool:
    arguments = iter(arguments)
    for argument in arguments:
        if argument == "--":
            return False
        if argument in VALUE_OPTIONS:
            next(arguments, None)
        elif not argument.startswith("-"):
            return argument in MANAGEMENT
    return False
