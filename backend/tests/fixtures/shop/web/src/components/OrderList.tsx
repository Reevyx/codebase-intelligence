import type { Order } from "@/api/types";

export const OrderList = ({ orders }: { orders: Order[] }) => <ul>{orders.map((o) => <li key={o.id}>{o.id}</li>)}</ul>;
