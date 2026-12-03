export interface Item { id: number; name: string; price: number }

export async function fetchItems(): Promise<Item[]> {
  const response = await fetch("/api/items");
  return response.json();
}
