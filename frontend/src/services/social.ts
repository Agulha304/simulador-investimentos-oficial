// Amigos, partidas multiplayer, bolsa entre jogadores, bens à venda e processo do funcionário. Valores monetários chegam como string.
import { request } from "./api";

const post = (body: unknown = {}) => ({ method: "POST", body: JSON.stringify(body) });

export interface FriendRow { friendship_id: number; id: number; name: string; online?: boolean }
export interface MatchMember { account_id: number; name: string; status: "INVITED" | "JOINED" | "DECLINED"; relation: string; game_name: string | null; host: boolean; month: string | null; commander: boolean }
export interface MatchRow { id: number; name: string; my_status: "INVITED" | "JOINED"; my_game_id: number | null; i_am_host: boolean; host: string; relation: string; members: MatchMember[]; rank_mode: "FREE" | "RANKED"; time_mode: "INDEPENDENT" | "SYNC" }
export interface SocialOverview { friends: FriendRow[]; incoming: FriendRow[]; outgoing: FriendRow[]; link_token: string | null; matches: MatchRow[]; relations: string[] }
export interface SearchRow { id: number; name: string; relation: "FRIEND" | "PENDING" | null }
export interface ShareRow { listing_id: number; ticker: string; company: string; owner: string; price: string; available: number; my_shares: number; my_value: string }
export interface OfferRow { id: number; good_id: number; name: string; category: string; price: string; value: string; seller: string }
export interface MpState {
  in_match: boolean; match: string | null; players: { name: string; game_id: number; person_id: number | null; stage: string | null; month: string | null; match: string }[]; market: ShareRow[];
  offers: { mine: OfferRow[]; others: OfferRow[] }; holdings_value: string;
}
export interface LawsuitClaim { key: string; label: string; hint: string; chance: number }
export interface LawsuitJob { job_id: number; title: string; employer: string; kind: string; net: string; active: boolean; claims: LawsuitClaim[] }
export interface LawsuitResult { won: boolean; claim: string; award: string; lawyer_cost: string; net: string; message: string }
export interface HireableFriend { person_id: number; name: string; stage: string; affinity: number; age: number; occupation: string; player: boolean; working: boolean }
export interface TripResult { country: string; cost: string; went: string[]; declined: string[] }

export const RELATION_LABEL: Record<string, string> = { NONE: "Só amigos", MOTHER: "Minha mãe", FATHER: "Meu pai", BROTHER: "Meu irmão", SISTER: "Minha irmã" };

export const social = {
  overview: () => request<SocialOverview>("/social/overview"),
  search: (q: string) => request<SearchRow[]>(`/social/search?q=${encodeURIComponent(q)}`),
  friendRequest: (user_id: number) => request<unknown>("/social/friends/request", post({ user_id })),
  friendRespond: (id: number, accept: boolean) => request<unknown>(`/social/friends/${id}/respond`, post({ accept })),
  friendRemove: (userId: number) => request<unknown>(`/social/friends/${userId}`, { method: "DELETE" }),
  linkCreate: () => request<{ token: string }>("/social/link", post()),
  linkOpen: (token: string) => request<{ id: number; name: string }>("/social/link/open", post({ token })),
  matchCreate: (name: string, game_id: number, rank_mode: "FREE" | "RANKED" = "FREE", time_mode: "INDEPENDENT" | "SYNC" = "INDEPENDENT", commander_id?: number) =>
    request<unknown>("/social/matches", post({ name, game_id, rank_mode, time_mode, commander_id })),
  setCommander: (id: number, account_id: number) => request<unknown>(`/social/matches/${id}/commander`, { method: "PUT", body: JSON.stringify({ account_id }) }),
  propose: (person_id: number, kind: "FRIEND" | "DATING" | "MARRIED") => request<{ message: string }>("/multiplayer/propose", post({ person_id, kind })),
  endRelation: (person_id: number) => request<unknown>(`/life/people/${person_id}/relationship`, post({ action: "end" })),
  askFriend: (eventId: number, person_id: number) => request<{ helped: boolean; message: string }>(`/multiplayer/events/${eventId}/ask-friend`, post({ person_id })),
  matchInvite: (id: number, friend_id: number, relation: string) => request<unknown>(`/social/matches/${id}/invite`, post({ friend_id, relation })),
  matchRespond: (id: number, accept: boolean, game_id?: number) => request<unknown>(`/social/matches/${id}/respond`, post({ accept, game_id })),
  matchLeave: (id: number) => request<unknown>(`/social/matches/${id}/leave`, post()),
  state: () => request<MpState>("/multiplayer/state"),
  buyShares: (listing_id: number, shares: number) => request<unknown>("/multiplayer/shares/buy", post({ listing_id, shares })),
  sellShares: (listing_id: number, shares: number) => request<unknown>("/multiplayer/shares/sell", post({ listing_id, shares })),
  offerCreate: (good_id: number, price: string) => request<unknown>("/multiplayer/offers", post({ good_id, price })),
  offerCancel: (id: number) => request<unknown>(`/multiplayer/offers/${id}`, { method: "DELETE" }),
  offerBuy: (id: number) => request<unknown>(`/multiplayer/offers/${id}/buy`, post()),
  lawsuitOptions: () => request<LawsuitJob[]>("/lawsuit/options"),
  lawsuitFile: (job_id: number, claim: string, friend_lawyer_id?: number) => request<LawsuitResult>("/lawsuit", post({ job_id, claim, friend_lawyer_id })),
  friendsToHire: (companyId: number) => request<HireableFriend[]>(`/companies/${companyId}/friends`),
  hireFriend: (companyId: number, body: { person_id: number; role: string; salary: string; hours_week: number; schedule: string; regime: string; confirm_risk?: boolean }) =>
    request<{ accepted: boolean; status: string; message: string }>(`/companies/${companyId}/hire-friend`, post({ ...body, idempotency_key: crypto.randomUUID().replace(/-/g, "") })),
  tripQuote: (country: string, people: number) => request<{ cost: string }>(`/life/trip-quote?country=${country}&people=${people}`),
  trip: (country: string, companion_ids: number[]) => request<TripResult>("/life/trip", post({ country, companion_ids })),
};
