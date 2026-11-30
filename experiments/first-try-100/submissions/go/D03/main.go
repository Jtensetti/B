package main

import (
	"fmt"
	"path"
)

func main() {
	fmt.Println(path.Join("/var/log", "app.log"))
	fmt.Println(path.Ext("report.tar.gz"))
}
