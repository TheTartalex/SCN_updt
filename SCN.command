#!/bin/sh
# doppio clic su macOS: tutto il lavoro lo fa SCN.sh (5.33: prima era una copia, rimasta indietro con le versioni)
cd "$(dirname "$0")" || exit 1
exec /bin/sh ./SCN.sh "$@"
