#!/usr/bin/env bash
# audit-ready-memory benchmark set with timings (humemai/audit-ready-memory#15).
# Started by the Humem Worker as `bash ./run_ab.sh` with OUT set; the Worker pins the unit to its lane's cores.
# Everything, setup included, runs inside the job. Smoke run: SIZES=60 REPS=1 OUT=smoke bash ./run_ab.sh
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
commit=7f5e3f3
out="$here/${OUT:?OUT is not set}"
repo="$here/repo"
reps=${REPS:-3}
read -r -a sizes <<<"${SIZES:-1000 10000}"
uv=$(command -v uv || echo "$HOME/.local/bin/uv")

[ -d "$repo/.git" ] || git clone -q https://github.com/humemai/audit-ready-memory "$repo"
git -C "$repo" fetch -q origin
git -C "$repo" checkout -q --detach "$commit"
cd "$repo"
"$uv" sync --locked -q
mkdir -p "$out"
{
    echo "commit=$(git rev-parse HEAD)"
    echo "lane=${HUMEM_HOST_LANE:-none} cpus=${HUMEM_HOST_CPUS:-none}"
    grep Cpus_allowed_list /proc/self/status
    lscpu | grep -E 'Model name'
    free -g | sed -n 2p
    uname -r
    cat /proc/loadavg
} >"$out/host.txt"

worst=0
for rep in $(seq 1 "$reps"); do
    echo "$(date -Is) rep $rep of $reps"
    rc=0
    "$uv" run --locked python -m benchmarks.run --performance --sizes "${sizes[@]}" --out "$out/rep$rep" >"$out/rep$rep.log" 2>&1 || rc=$?
    echo "$(date -Is) rep $rep rc=$rc"
    [ "$rc" -le "$worst" ] || worst=$rc
done
cat /proc/loadavg >>"$out/host.txt"
exit "$worst"
