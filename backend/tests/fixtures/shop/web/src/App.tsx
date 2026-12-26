import { useEffect, useState } from "react";
import { fetchOrders, ApiClient } from "./api";
import { OrderList } from "./components/OrderList";
import type { Order } from "./api/types";

export default function App() {
  const [orders, setOrders] = useState<Order[]>([]);
  useEffect(() => {
    fetchOrders().then(setOrders);
    const client = new ApiClient("/api");
    client.get("/orders");
  }, []);
  return <OrderList orders={orders} />;
}
