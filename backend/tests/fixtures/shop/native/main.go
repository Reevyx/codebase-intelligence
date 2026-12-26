package main

import "fmt"

type Store struct{}

func (s *Store) Save(id int) error { return nil }

func main() { fmt.Println("hola") }
