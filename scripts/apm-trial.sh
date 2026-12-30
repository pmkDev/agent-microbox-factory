#!/usr/bin/env bash
# Can APM fetch skills for a factory from a private marketplace? (docs/apm-trial.md)
#
#   scripts/apm-trial.sh
#
# Needs git, uv, and gh signed in to GitHub. It costs nothing. It creates the private
# repository "factory-skills-trial" in your account, or uses the one that an earlier call has
# created, and works in a new folder under /tmp otherwise. What you have set up for APM stays as it is;
# APM itself still puts two empty files into ~/.cache/apm and ~/.apm-local.
#
# With SOURCE=<https address of an empty git repository> it uses that one, and asks no GitHub. Then it
# also needs SECRET, the password that git signs in with there, to look for it afterwards. The address
# itself must not hold a credential: it is shown.
set -euo pipefail

APM_VERSION=1.0.2
NEWEST=2026-12-27  # nothing that APM needs may be younger: it asks for ranges, not for versions
work=$(mktemp -d /tmp/apm-trial.XXXXXX)
report=$work/report.txt
# The register of marketplaces and the cache of APM, apart from your own.
export APM_HOME=$work/apm-home APM_CACHE_DIR=$work/apm-cache
failed=0

run_apm=(uvx --quiet --exclude-newer "$NEWEST" --from "apm-cli==$APM_VERSION" apm)
apm() { "${run_apm[@]}" "$@" < /dev/null; }  # nobody can answer
# Another machine: nothing of what APM knows or has fetched is there.
elsewhere() { (export APM_HOME=$work/other-home APM_CACHE_DIR=$work/other-cache; "$@"); }
say() { printf '\n== %s\n' "$*"; }
check() {  # check <what holds> <command …>
  local what=$1; shift
  if "$@"; then echo "OK      $what"; else echo "FAILED  $what"; failed=1; fi
}
same() { [ -n "$1" ] && [ "$1" = "$2" ]; }
locked() { sed -n 's/^ *resolved_commit: *//p' "$1/apm.lock.yaml" | head -n 1; }
says() { grep -q "Version $2 of tidy" "$1/.agents/skills/tidy/SKILL.md"; }
files() { (cd "$1" && find . -type f -not -path './apm_modules/*' | sort); }
install() { (cd "$1" && shift && apm install "$@" --target agent-skills --only apm); }

repository() {  # the address of the marketplace; creates it when it is not there
  if [ -n "${SOURCE:-}" ]; then echo "$SOURCE"; return; fi
  local name; name=$(gh api user --jq .login)/factory-skills-trial
  gh repo view "$name" > /dev/null 2>&1 ||
    gh repo create "$name" --private --description "Test marketplace of agent-microbox-factory" >&2
  [ "$(gh repo view "$name" --json isPrivate --jq .isPrivate)" = true ] ||
    { echo "$name is not private" >&2; return 1; }
  echo "https://github.com/$name"
}

write_marketplace() {  # write_marketplace <folder> <version>
  local plugin=$1/plugins/trial skill
  mkdir -p "$1/.claude-plugin" "$plugin/.claude-plugin" "$plugin/hooks" "$plugin/bin"
  cat > "$1/.claude-plugin/marketplace.json" <<'END'
{"name": "factory-skills-trial", "owner": {"name": "factory"}, "plugins": [
  {"name": "trial", "source": "./plugins/trial", "description": "Two skills, a hook, an MCP server"}
]}
END
  echo '{"name": "trial", "description": "Two skills, a hook, an MCP server", "license": "MIT"}' \
    > "$plugin/.claude-plugin/plugin.json"
  echo '{"hooks": {"SessionStart": [{"hooks": [{"type": "command", "command": "echo hook"}]}]}}' \
    > "$plugin/hooks/hooks.json"
  echo '{"mcpServers": {"trial": {"command": "echo", "args": ["mcp"]}}}' > "$plugin/.mcp.json"
  printf '#!/bin/sh\necho program\n' > "$plugin/bin/trial"
  for skill in tidy loud; do
    mkdir -p "$plugin/skills/$skill/scripts"
    printf -- '---\nname: %s\ndescription: For a trial.\nlicense: MIT\n---\nVersion %s of %s.\n' \
      "$skill" "$2" "$skill" > "$plugin/skills/$skill/SKILL.md"
    echo "Notes of $skill." > "$plugin/skills/$skill/notes.md"
    printf '#!/bin/sh\necho %s\n' "$skill" > "$plugin/skills/$skill/scripts/run.sh"
    chmod +x "$plugin/skills/$skill/scripts/run.sh"
  done
  chmod +x "$plugin/bin/trial"
  printf 'MIT License\n\nCopyright (c) 2026 the factory\n' > "$plugin/LICENSE"
}

publish() {  # publish <version>: the commit
  write_marketplace "$work/source" "$1"
  git -C "$work/source" add --all
  git -C "$work/source" -c user.name=factory -c user.email=factory@localhost \
    -c commit.gpgsign=false commit --quiet --allow-empty --message "Version $1"
  "${git[@]}" -C "$work/source" push --quiet origin HEAD:main >&2
  git -C "$work/source" rev-parse HEAD
}

# Without any credential: no sign-in of gh, no helper of git, no token in the environment.
stranger() {
  local kept=() name
  for name in PATH GIT_SSL_CAINFO SSL_CERT_FILE REQUESTS_CA_BUNDLE HTTPS_PROXY NO_PROXY; do
    [ -z "${!name:-}" ] || kept+=("$name=${!name}")
  done
  env -i "${kept[@]}" LC_ALL=C HOME="$work/nobody" APM_HOME="$work/nobody/apm-home" \
    APM_CACHE_DIR="$work/nobody/apm-cache" UV_CACHE_DIR="$(uv cache dir)" \
    UV_PYTHON_INSTALL_DIR="$(uv python dir)" GIT_CONFIG_NOSYSTEM=1 GIT_TERMINAL_PROMPT=0 \
    "$@" < /dev/null
}
is_asked_to_sign_in() {  # so the server is reached, and what follows is no broken connection
  { stranger git ls-remote "$source" 2>&1 || true; } | grep -F "could not read Username"
}
gets_nothing() { ! stranger "${run_apm[@]}" marketplace add "$source" --name trial 2>&1; }

# grep ends with 1 when it found nothing, and with 2 when it could not look. The credential comes in as
# a file, because everybody on the machine can read the arguments of a program.
without_secret() {
  local ended=0
  grep -rqF -f <(printf '%s\n' "$secret") -- "$1" || ended=$?
  [ "$ended" = 1 ]
}
without_sign_in() {  # in the settings of the git repositories that APM keeps
  local ended=0
  grep -rqiE --include=config 'extraheader|://[^/ ]*@' -- "$1" || ended=$?
  [ "$ended" = 1 ]
}

trial() {
  local one=$work/one again=$work/again back=$work/back chosen=$work/chosen first second secret
  local git=(git -c credential.https://github.com.helper= \
    -c "credential.https://github.com.helper=!gh auth git-credential")
  mkdir -p "$one" "$again" "$back" "$chosen" "$work/nobody"
  say "The private marketplace"
  source=$(repository) || return 1
  echo "$source, $(apm --version)"
  "${git[@]}" clone --quiet "$source" "$work/source" || return 1
  first=$(publish one) || return 1
  check "whoever has no credential is asked for one" is_asked_to_sign_in
  check "APM starts without one" stranger "${run_apm[@]}" --version
  check "and gets nothing" gets_nothing
  check "it can be registered" apm marketplace add "$source" --name trial --ref main

  say "One skill of the plugin"
  check "it is installed without a question" install "$one" trial@trial --skill tidy
  files "$one"
  check "it is there with its further files" test -f "$one/.agents/skills/tidy/notes.md"
  check "its script can be executed" test -x "$one/.agents/skills/tidy/scripts/run.sh"
  check "the other skill is not there" test ! -e "$one/.agents/skills/loud"
  check "no hook and no MCP server is set up" \
    test ! -e "$one/.claude" -a ! -e "$one/.mcp.json" -a ! -e "$one/.agents/plugins"
  check "the lock file names the exact commit" same "$(locked "$one")" "$first"
  cat "$one/apm.yml" "$one/apm.lock.yaml"
  say "What APM keeps of the whole plugin"
  (cd "$one" && find apm_modules -type f | sort)

  say "The source moves on"
  second=$(publish two) || return 1
  cp "$one/apm.yml" "$one/apm.lock.yaml" "$again/"
  check "another machine gets the locked commit" elsewhere install "$again" --frozen
  check "with the old text" says "$again" one
  cp "$one/apm.yml" "$one/apm.lock.yaml" "$back/"
  check "another install is no update" install "$one"
  check "it keeps the commit" same "$(locked "$one")" "$first"
  (cd "$one" && apm update --yes --target agent-skills) || echo "(apm update ended with $?)"
  check "an update brings the new commit" same "$(locked "$one")" "$second"
  check "and the new text" says "$one" two
  cp "$back/apm.yml" "$back/apm.lock.yaml" "$one/"
  check "the old lock file goes back" install "$one" --frozen
  check "to the old text" says "$one" one
  elsewhere apm marketplace add "$source" --name trial --ref main > /dev/null
  check "a commit can be asked for by its id" \
    elsewhere install "$chosen" "trial@trial#$first" --skill tidy
  check "it is the one that the lock file names" same "$(locked "$chosen")" "$first"
  check "and its text" says "$chosen" one
  cat "$chosen/apm.yml"

  say "Credentials"
  (cd "$one" && apm auth github.com) || true  # before the search, which reads the report too
  secret=${SECRET:-$(gh auth token)}
  check "there is one to look for" test -n "$secret"
  check "it is nowhere in what was fetched, nor in the home and the cache of APM" without_secret "$work"
  check "no git repository of APM holds a sign-in" without_sign_in "$work"
}

if [ -n "${SOURCE:-}" ] && [ -z "${SECRET:-}" ]; then
  echo "SOURCE needs SECRET, see the top of this file" >&2
  exit 2
fi
if { trial && [ "$failed" = 0 ]; } 2>&1 | tee "$report"; then
  echo "Everything holds. The report: $report"
else
  echo "Something does not hold, see above. The report: $report"
  exit 1
fi
