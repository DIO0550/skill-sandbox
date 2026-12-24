#!/bin/sh
set -eu
umask 077
mkdir -p /home/claude/.claude/skills /home/claude/.agents /tmp/input
tar --no-same-owner -xf - -C /tmp/input
if [ -d /tmp/input/project ]; then
  cp -R /tmp/input/project/. /workspace/
fi
if [ -d /tmp/input/skills ]; then
  cp -R /tmp/input/skills/. /home/claude/.claude/skills/
fi
ln -s /home/claude/.claude/skills /home/claude/.agents/skills
rm -rf /tmp/input
