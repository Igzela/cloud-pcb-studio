set -eu
for i in 5 1 2 3 4 10 11; do
  for stage in input refilled; do
    file="$1/test$i/$stage"
    for j in 1 2; do
      timeout 40 kicad-cli pcb drc --all-track-errors --format json -o "$file-$j.json" "$file.kicad_pcb" || echo "Not tested $file $j"
    done
  done
done
