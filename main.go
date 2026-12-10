package main

import (
	_ "embed"
	"encoding/json"
	"log"
	"os"
	"strings"

	"github.com/egoist/mygo"
	"snp_ports_modify_go/internal/desktop"
)

//go:embed assets/icon.png
var icon []byte

//go:embed mygo.json
var manifest []byte

func main() {
	if len(os.Args) == 2 && os.Args[1] == "--licenses" {
		if err := writeLicenses(os.Stdout); err != nil {
			log.Fatal(err)
		}
		return
	}
	var info struct{ Name, Version string }
	if err := json.Unmarshal(manifest, &info); err != nil {
		log.Fatal(err)
	}
	mygo.App.SetName(info.Name)
	mygo.App.SetVersion(info.Version)
	var licenses strings.Builder
	if err := writeLicenses(&licenses); err != nil {
		log.Fatal(err)
	}
	if err := desktop.Run(credit(), strings.ReplaceAll(licenses.String(), "\r\n", "\n"), icon); err != nil {
		log.Fatal(err)
	}
}
