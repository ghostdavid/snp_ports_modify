package main

import (
	_ "embed"
	"encoding/json"
	"log"
	"os"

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
	var info struct{ Version string }
	if err := json.Unmarshal(manifest, &info); err != nil {
		log.Fatal(err)
	}
	mygo.App.SetVersion(info.Version)
	if err := desktop.Run(credit(), icon); err != nil {
		log.Fatal(err)
	}
}
