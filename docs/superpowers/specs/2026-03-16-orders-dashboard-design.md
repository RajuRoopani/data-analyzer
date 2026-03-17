# Orders Dashboard — Design Spec
**Date:** 2026-03-16
**Context:** Cloud Kitchens / City Storage Systems — Principal Engineer Interview Challenge
**Constraint:** 3 hours, TypeScript, in-browser, real-time orders from a server API, price range search

---

## 1. Problem Statement

Build an in-browser application that:
1. Displays Orders in real-time as they arrive from a WebSocket server
2. Allows users to filter Orders by price range (min/max)
3. Handles tens of thousands of orders gracefully (large scale)
4. Is production-quality, extensible, concurrent, well-tested

---

## 2. Architecture Overview

Two-package structure within a single repo:

```
orders-realtime/
├── server/          # Mock WebSocket + REST server (Node.js + Express + ws)
└── src/             # React frontend (Vite + React 18 + TypeScript)
```

### Layer Boundaries (strict — enforced by import rules)

| Layer | Depends On | Description |
|---|---|---|
| `utils/` | nothing | Pure algorithms — SortedList, priceIndex |
| `types/` | nothing | Domain types only |
| `store/` | utils, types | Zustand store |
| `services/` | types | WebSocket connection lifecycle |
| `workers/` | types | Off-thread parsing and batching |
| `hooks/` | store, services, workers | Wire layers together |
| `components/` | hooks, types | Render only — never touch store/services directly |

---

## 3. Folder Structure

```
orders-realtime/
├── server/
│   └── src/
│       ├── index.ts                # Express + ws server on :3001
│       ├── orderGenerator.ts       # Generates fake orders on interval
│       └── types.ts
│
├── src/
│   ├── types/
│   │   └── order.ts                # Domain types + WebSocket event types
│   ├── utils/
│   │   ├── sortedList.ts           # Generic binary-search sorted list
│   │   └── priceIndex.ts           # Price-range query built on SortedList
│   ├── workers/
│   │   └── orderProcessor.worker.ts  # Parse, validate, deduplicate, batch
│   ├── services/
│   │   └── websocketService.ts     # Connection + exponential backoff reconnect
│   ├── store/
│   │   └── orderStore.ts           # Zustand: Map<id,Order> + PriceIndex
│   ├── hooks/
│   │   ├── useWebSocket.ts         # Connects service → worker → store
│   │   └── useOrderSearch.ts       # Derived filtered view with useDeferredValue
│   ├── components/
│   │   ├── ConnectionStatus.tsx    # Connection state banner
│   │   ├── StatsPanel.tsx          # Live total, avg price, throughput
│   │   ├── OrderFilters.tsx        # Min/max price inputs + result count
│   │   ├── OrderList.tsx           # Virtual scroll via @tanstack/virtual
│   │   └── OrderCard.tsx           # Pure presentational row
│   ├── App.tsx
│   └── main.tsx
│
└── tests/
    ├── unit/
    │   ├── sortedList.test.ts
    │   ├── priceIndex.test.ts
    │   ├── orderStore.test.ts
    │   └── orderProcessor.test.ts
    └── integration/
        └── orderFlow.test.tsx
```

---

## 4. Data Model

```typescript
type OrderStatus = 'pending' | 'processing' | 'ready' | 'delivered' | 'cancelled';

interface OrderItem {
  id: string;
  productName: string;
  quantity: number;
  unitPrice: number;
}

interface Order {
  id: string;
  customerId: string;
  customerName: string;
  items: OrderItem[];
  totalPrice: number;
  status: OrderStatus;
  createdAt: string;   // ISO-8601
  updatedAt: string;   // ISO-8601
}

// WebSocket wire format
type OrderEvent =
  | { type: 'ORDER_CREATED'; payload: Order }
  | { type: 'ORDER_UPDATED'; payload: Order }
  | { type: 'SNAPSHOT';      payload: Order[] };  // initial bulk load
```

---

## 5. Data Structures

### Primary Store: Two Parallel Structures

```
ordersById:  Map<string, Order>       — O(1) lookup / create / update / delete
priceIndex:  SortedList<PriceEntry>   — sorted by totalPrice for range queries

PriceEntry = { price: number; id: string }
```

### SortedList\<T\>

Generic utility backed by a plain array. Uses binary search to find the insertion boundary.

| Operation | Dominant complexity |
|---|---|
| insert | O(n) — binary search is O(log n) but array splice is O(n) |
| remove | O(n) — binary search finds the price boundary in O(log n), then linear scan within that price tier to find the exact `{price, id}` entry (multiple orders can share the same price); splice is O(n) |
| range(min, max) | O(log n + k) where k = results returned |

**Duplicate-price note:** `remove(price, id)` binary-searches to the price boundary, then scans linearly within entries sharing that price to match the specific id. This is O(m) where m is the count of orders at that exact price — negligible in practice but worth acknowledging.

For write-heavy scenarios beyond this scale, a skip list or B-tree would be the next step. The interface is identical — implementation is swappable.

### Why Two Structures?

Updates to `totalPrice` require remove + re-insert in the index. By storing only `{ price, id }` in the index (not the full Order), the splice is cheap and the canonical Order object lives in one place (the Map). No duplication, no stale data.

### ORDER_UPDATED Price-Change Path (store responsibility)

On `ORDER_UPDATED`, the store must:
1. Retrieve the *existing* `Order` from `ordersById` to get `oldPrice`
2. Call `priceIndex.remove(oldPrice, id)`
3. Call `priceIndex.insert(newPrice, id)`
4. Overwrite `ordersById.set(id, newOrder)`

This is the only safe path — the worker passes only the new state; only the store knows the old state.

### Derived State (computed on read, never stored)

```typescript
filteredOrders = priceIndex
  .range(minPrice, maxPrice)
  .map(entry => ordersById.get(entry.id)!)
```

---

## 6. Concurrency Model

### Three-Layer Pipeline

```
WebSocket (network)
    │  raw string frames
    ▼
Web Worker (background thread)
    │  • JSON.parse + schema validation
    │  • burst deduplication: Map<id, OrderEvent>, last-write-wins
    │  • batches into 100ms flush windows
    │  • emits: { type: 'BATCH_READY', orders: OrderEvent[] }
    ▼
Main Thread
    │  • updates Zustand store (Map + price index)
    │  • wrapped in React 18 useTransition (interruptible)
    ▼
React render
    │  • useDeferredValue on price filter state (non-blocking search)
    │  • @tanstack/virtual renders ~20 DOM nodes regardless of list size
    ▼
DOM
```

### Worker ↔ Main Thread Protocol

```typescript
// Main → Worker
{ type: 'PROCESS_MESSAGE'; data: string }

// Worker → Main
{ type: 'BATCH_READY';  orders: OrderEvent[] }
{ type: 'PARSE_ERROR';  raw: string; error: string }
```

On `PARSE_ERROR`, the main thread logs to the console and increments a `parseErrorCount` counter in the store. No UI is required in v1, but the counter is observable for debugging and future alerting.

### Worker Trade-off Rationale

At steady-state rates (2–5 orders/sec) the worker adds latency and complexity with no benefit. The payoff is the `SNAPSHOT` case — thousands of orders arriving at once on initial connect or reconnect — and the 100ms batch window which prevents store thrashing under bursts. The design is intentionally built for the worst case, not the average case.

### Reconnection Strategy

`WebSocketService` implements exponential backoff:
- Delays: 1s → 2s → 4s → 8s → 16s
- Max attempts: 5
- After 5 failures: surfaces `'error'` status to UI — user sees banner and can manually retry

---

## 7. Server API Contract

### WebSocket: `ws://localhost:3001/ws`

Emits `OrderEvent` JSON strings. On connect, immediately sends a `SNAPSHOT` of existing orders, then streams `ORDER_CREATED` and `ORDER_UPDATED` events.

### REST: `GET /api/orders`

Returns `Order[]` — used as fallback if WebSocket is unavailable and for testing.

### Mock Generator

Produces 2–5 new orders per second, randomly updates 1–2 existing orders per second. Configurable via env vars for load testing.

---

## 8. Component Design

### Layout

```
┌─────────────────────────────────────────────────────┐
│ 🟢 Connected                    Orders Dashboard    │
├──────────────┬──────────────┬───────────────────────┤
│ Total: 12,847│ Avg: $34.20  │ Throughput: 8/sec     │
├──────────────┴──────────────┴───────────────────────┤
│ Min Price: [____]   Max Price: [____]   847 results │
├─────────────────────────────────────────────────────┤
│ #A1F2  John Smith    3 items   $42.50  ● delivered  │
│ #B3C9  Jane Doe      1 item    $12.00  ● pending    │
│ #C7D1  Alex Kim      5 items   $89.99  ● processing │
│  ...virtual scroll...                               │
└─────────────────────────────────────────────────────┘
```

### Component Responsibilities

| Component | Responsibility |
|---|---|
| `ConnectionStatus` | Reads `connectionStatus` from store. Color-coded pill + reconnect count. |
| `StatsPanel` | Reads `totalCount`, `avgPrice`, `throughput` from store. Throughput: store tracks a `recentTimestamps: number[]` ring buffer of the last 100 event arrival times (epoch ms); a `useThroughput` hook computes `count within last 5s / 5` on a 1s `setInterval`. Updates throttled to 1s. |
| `OrderFilters` | Controlled min/max inputs. Passes `minPrice` / `maxPrice` up via props callback to `App.tsx`. `App.tsx` owns this state and passes it down to `useOrderSearch` — filters are UI concern, not domain concern, so they live outside the Zustand store. |
| `OrderList` | Receives filtered `Order[]` from `useOrderSearch`. Feeds to `@tanstack/virtual`. Prepends new orders. |
| `OrderCard` | Pure presentational. `React.memo` + stable key on `order.id`. |

---

## 9. Testing Strategy

**Framework:** Vitest + React Testing Library + `@vitest/coverage-v8`

### Unit Tests (pure logic)

| File | Coverage |
|---|---|
| `sortedList.test.ts` | Insert maintains sort order; binary search correctness; range boundaries; duplicate prices; empty list |
| `priceIndex.test.ts` | Add/update/remove syncs index; range returns correct IDs; price change triggers remove+re-insert |
| `orderStore.test.ts` | `ORDER_CREATED` adds to Map+index; `ORDER_UPDATED` re-indexes; `ORDER_UPDATED` with price change removes old entry and inserts new entry; `SNAPSHOT` bulk loads; duplicate ID is idempotent |

### Integration Tests (wired components)

| File | Coverage |
|---|---|
| `orderFlow.test.tsx` | WS message → worker → store → card renders; price filter hides out-of-range cards; disconnect → reconnect banner |

### Worker Tests

`orderProcessor.test.ts` — valid JSON parses; malformed JSON emits `PARSE_ERROR`; burst of 10 same-ID updates deduplicates to 1.

### Philosophy

Unit tests own the algorithms — `SortedList` and `priceIndex` are the highest-risk code; they get the most cases. Integration tests own data flow — prove layers talk correctly without coupling to implementation details. We do not test React or Zustand internals.

---

## 10. Tech Stack

| Concern | Choice | Reason |
|---|---|---|
| Bundler | Vite | Fast HMR, first-class TS + Worker support |
| UI | React 18 | `useTransition` + `useDeferredValue` for concurrency |
| State | Zustand | Lightweight, plain-function stores (easy to test) |
| Virtual scroll | @tanstack/virtual | Headless, no opinion on styling |
| Styling | Tailwind CSS | Fast, consistent, no runtime overhead |
| Server | Express + ws | Minimal, well-understood |
| Tests | Vitest + RTL | Fast, Vite-native, compatible with jsdom |
