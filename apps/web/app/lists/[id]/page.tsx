"use client";

import { use } from "react";
import { ListDetail } from "./list-detail";

export default function ListDetailPage({ params }: { params: Promise<{ id: string }> }) {
  const { id: listId } = use(params);
  return <ListDetail listId={listId} />;
}
