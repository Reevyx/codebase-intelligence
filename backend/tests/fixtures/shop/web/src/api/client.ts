import type { Order } from "./types";

export interface Transport {
  get(path: string): Promise<unknown>;
}

/** Cliente HTTP mínimo. */
export class ApiClient implements Transport {
  constructor(private base: string) {}

  async get(path: string) {
    const response = await fetch(this.base + path);
    return this.parse(response);
  }

  private parse(response: Response) {
    return response.json();
  }
}

const shared = new ApiClient(import.meta.env.VITE_API_URL);

export async function fetchOrders(): Promise<Order[]> {
  return (await shared.get("/orders")) as Order[];
}
