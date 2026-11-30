package main

import "fmt"

type OrderState interface {
	isOrderState()
}

type Draft struct{}

func (Draft) isOrderState() {}

type Paid struct {
	Amount int
}

func (Paid) isOrderState() {}

type Shipped struct {
	Code string
}

func (Shipped) isOrderState() {}

type Cancelled struct{}

func (Cancelled) isOrderState() {}

func describe(s OrderState) string {
	switch v := s.(type) {
	case Draft:
		return "draft"
	case Paid:
		return fmt.Sprintf("paid:%d", v.Amount)
	case Shipped:
		return fmt.Sprintf("shipped:%s", v.Code)
	case Cancelled:
		return "cancelled"
	default:
		panic("unreachable order state")
	}
}

func main() {
	states := []OrderState{
		Draft{},
		Paid{Amount: 250},
		Shipped{Code: "SE99"},
		Cancelled{},
	}
	for _, s := range states {
		fmt.Println(describe(s))
	}
}
