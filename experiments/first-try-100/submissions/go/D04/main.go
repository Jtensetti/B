package main

import (
	"fmt"
	"html"
	"net/url"
)

func main() {
	fmt.Println(html.EscapeString("<b>B</b>"))
	fmt.Println(url.PathEscape("a b"))
}
