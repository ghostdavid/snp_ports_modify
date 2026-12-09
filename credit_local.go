//go:build portcut_local

package main

import (
	_ "embed"
	"strings"
)

//go:embed .local/author.txt
var packagedCredit string

func credit() string { return strings.TrimSpace(strings.TrimPrefix(packagedCredit, "\ufeff")) }
