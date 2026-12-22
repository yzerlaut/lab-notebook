# === python ===
alias python="uv run python"

# === git ===

gca () {
   git commit -a -m "$1"
}

gcp () {
   git commit -a -m "$1"
   git push
}

