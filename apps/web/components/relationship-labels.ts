import type { HouseholdRelationship } from "@mykhaya/shared-types";

/** How a member's relationship to the Home reads in the consumer app: the
 *  Members page and the desktop rail's member card. */
export const relationshipLabels: Record<HouseholdRelationship, string> = {
  home_admin: "Home Admin",
  partner: "Partner",
  adult: "Adult",
  child: "Child",
  extended_family: "Extended Family",
  friend: "Friend",
  review_required: "Needs review",
};
