import { test } from "vitest";
import { fetchOrders } from "./api";

test("pide los pedidos", async () => {
  await fetchOrders();
});
