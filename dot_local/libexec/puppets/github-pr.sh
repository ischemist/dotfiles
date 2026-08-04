# shellcheck shell=bash

# Keep the GitHub response contract in one place for both commands and tests.
# shellcheck disable=SC2016
PUPPET_PR_JQ='length as $n | if $n == 1 then [($n|tostring), .[0].state, (.[0].mergedAt // "-"), .[0].headRefOid, (.[0].number|tostring)] | @tsv else [($n|tostring), "-", "-", "-", "-"] | @tsv end'

puppet_load_pr() {
  local pr_data

  pr_data=$(gh pr list --head "$1" --state all --limit 100 \
    --json number,state,mergedAt,headRefOid \
    --jq "$PUPPET_PR_JQ") || return 1
  # These globals are the sourced helper's return values.
  # shellcheck disable=SC2034
  IFS=$'\t' read -r PUPPET_PR_COUNT PUPPET_PR_STATE PUPPET_PR_MERGED_AT \
    PUPPET_PR_HEAD_OID PUPPET_PR_NUMBER <<< "$pr_data"
}
