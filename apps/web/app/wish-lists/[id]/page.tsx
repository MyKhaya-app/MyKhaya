"use client";

import { use } from "react";
import { WishlistDetailView } from "./wishlist-detail";

export default function WishlistDetailPage({ params }: { params: Promise<{ id: string }> }) {
  const { id: wishlistId } = use(params);
  return <WishlistDetailView wishlistId={wishlistId} />;
}
