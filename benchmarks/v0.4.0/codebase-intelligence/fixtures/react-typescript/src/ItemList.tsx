import React, { useEffect, useState } from "react";
import { fetchItems, Item } from "./api";

export function ItemList(): JSX.Element {
  const [items, setItems] = useState<Item[]>([]);
  useEffect(() => { fetchItems().then(setItems); }, []);
  return <ul>{items.map((item) => <li key={item.id}>{item.name}</li>)}</ul>;
}
