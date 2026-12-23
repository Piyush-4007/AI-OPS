#!/bin/sh
# Records all data sets in parallel. Takes about 40 minutes and 4 GB of memory.
cd "$(dirname "$0")" || exit 1
record() {
    NAME=$1 SEED=$2 MODE=$3 docker compose -p "aiops-ml-$1" up --exit-code-from collector > "data/$1.log" 2>&1
    NAME=$1 SEED=$2 MODE=$3 docker compose -p "aiops-ml-$1" down -v > /dev/null 2>&1
}
record train1 1 normal & record train2 2 normal &
record validation 3 faults & record test1 4 faults & record test2 5 faults &
wait
