# Orders Dashboard Implementation Plan

> **For agentic workers:** REQUIRED: Use superpowers:subagent-driven-development (if subagents available) or superpowers:executing-plans to implement this plan. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a real-time in-browser orders dashboard that streams orders via WebSocket, stores them efficiently using a Map + sorted price index, and lets users filter by price range — all handling tens of thousands of orders without UI jank.

**Architecture:** Vite + React 18 + TypeScript frontend consuming a mock Express/ws server. A Web Worker parses and batches incoming WebSocket messages off the main thread. A Zustand store holds a `Map<id, Order>` and a module-level `PriceIndex` (sorted list) for O(log n + k) range queries. React 18 `useTransition` + `useDeferredValue` keep the UI responsive at scale.

**Tech Stack:** Vite, React 18, TypeScript, Zustand, @tanstack/virtual, Tailwind CSS, Vitest, React Testing Library, Express, ws

---

## File Map

| File | Responsibility |
|---|---|
| `orders-realtime/package.json` | Client deps + scripts |
| `orders-realtime/vite.config.ts` | Vite + Vitest config with worker support |
| `orders-realtime/tsconfig.json` | Strict TS config |
| `orders-realtime/index.html` | Entry HTML |
| `orders-realtime/src/index.css` | Tailwind directives |
| `orders-realtime/src/main.tsx` | React root mount |
| `orders-realtime/src/App.tsx` | Root component — owns filter state, wires hooks |
| `orders-realtime/src/types/order.ts` | All domain types + event union |
| `orders-realtime/src/utils/sortedList.ts` | Generic binary-search sorted array |
| `orders-realtime/src/utils/priceIndex.ts` | Price-range index built on SortedList |
| `orders-realtime/src/workers/orderProcessor.worker.ts` | Off-thread parse, validate, deduplicate, batch |
| `orders-realtime/src/services/websocketService.ts` | WS connection lifecycle + exponential backoff |
| `orders-realtime/src/store/orderStore.ts` | Zustand store + module-level PriceIndex singleton |
| `orders-realtime/src/hooks/useWebSocket.ts` | Wires service → worker → store |
| `orders-realtime/src/hooks/useOrderSearch.ts` | Derived filtered + deferred view |
| `orders-realtime/src/hooks/useThroughput.ts` | 5s rolling window orders/sec |
| `orders-realtime/src/components/ConnectionStatus.tsx` | Connection state banner |
| `orders-realtime/src/components/StatsPanel.tsx` | Live total / avg / throughput |
| `orders-realtime/src/components/OrderFilters.tsx` | Min/max price inputs |
| `orders-realtime/src/components/OrderCard.tsx` | Single order row (memo) |
| `orders-realtime/src/components/OrderList.tsx` | Virtual scroll container |
| `orders-realtime/server/package.json` | Server deps |
| `orders-realtime/server/tsconfig.json` | Server TS config |
| `orders-realtime/server/src/types.ts` | Shared server types (identical to client types) |
| `orders-realtime/server/src/orderGenerator.ts` | Random order factory |
| `orders-realtime/server/src/index.ts` | Express + ws server |
| `orders-realtime/tests/setup.ts` | Vitest jsdom setup |
| `orders-realtime/tests/unit/sortedList.test.ts` | SortedList algorithm tests |
| `orders-realtime/tests/unit/priceIndex.test.ts` | PriceIndex tests |
| `orders-realtime/tests/unit/orderProcessor.test.ts` | Worker pure-function tests |
| `orders-realtime/tests/unit/orderStore.test.ts` | Zustand store tests |
| `orders-realtime/tests/integration/orderFlow.test.tsx` | End-to-end flow tests |

---

## Chunk 1: Project Scaffold + Types + Algorithms

### Task 1: Scaffold the project

**Files:**
- Create: `orders-realtime/package.json`
- Create: `orders-realtime/vite.config.ts`
- Create: `orders-realtime/tsconfig.json`
- Create: `orders-realtime/index.html`
- Create: `orders-realtime/src/index.css`
- Create: `orders-realtime/src/main.tsx`
- Create: `orders-realtime/tests/setup.ts`
- Create: `orders-realtime/tailwind.config.js`
- Create: `orders-realtime/postcss.config.js`
- Create: `orders-realtime/server/package.json`
- Create: `orders-realtime/server/tsconfig.json`

- [ ] **Step 1: Create the orders-realtime directory and install client deps**

```bash
mkdir -p /Users/rajuroopani/Work6/experiments/orders-realtime
cd /Users/rajuroopani/Work6/experiments/orders-realtime
npm create vite@latest . -- --template react-ts
npm install zustand @tanstack/react-virtual
npm install -D vitest @vitest/coverage-v8 jsdom @testing-library/react @testing-library/jest-dom @testing-library/user-event
npm install -D tailwindcss postcss autoprefixer
npx tailwindcss init -p
```

- [ ] **Step 2: Write `package.json`** (replace the one Vite generated)

```json
{
  "name": "orders-realtime",
  "version": "1.0.0",
  "private": true,
  "type": "module",
  "scripts": {
    "dev": "vite",
    "build": "tsc && vite build",
    "preview": "vite preview",
    "test": "vitest run",
    "test:watch": "vitest",
    "test:coverage": "vitest run --coverage",
    "server": "cd server && npm run dev"
  },
  "dependencies": {
    "react": "^18.3.1",
    "react-dom": "^18.3.1",
    "zustand": "^4.5.2",
    "@tanstack/react-virtual": "^3.5.0"
  },
  "devDependencies": {
    "@types/react": "^18.3.3",
    "@types/react-dom": "^18.3.0",
    "@vitejs/plugin-react": "^4.3.1",
    "@vitest/coverage-v8": "^1.6.0",
    "@testing-library/react": "^16.0.0",
    "@testing-library/jest-dom": "^6.4.6",
    "@testing-library/user-event": "^14.5.2",
    "jsdom": "^24.1.0",
    "typescript": "^5.5.3",
    "vite": "^5.3.4",
    "vitest": "^1.6.0",
    "tailwindcss": "^3.4.6",
    "postcss": "^8.4.39",
    "autoprefixer": "^10.4.19"
  }
}
```

- [ ] **Step 3: Write `vite.config.ts`**

```typescript
import { defineConfig } from 'vitest/config';
import react from '@vitejs/plugin-react';

export default defineConfig({
  plugins: [react()],
  worker: {
    format: 'es',
  },
  test: {
    globals: true,
    environment: 'jsdom',
    setupFiles: ['./tests/setup.ts'],
    coverage: {
      provider: 'v8',
      reporter: ['text', 'lcov'],
      include: ['src/**/*.ts', 'src/**/*.tsx'],
      exclude: ['src/main.tsx', 'src/**/*.worker.ts'],
    },
  },
});
```

- [ ] **Step 4: Write `tsconfig.json`**

```json
{
  "compilerOptions": {
    "target": "ES2022",
    "lib": ["ES2022", "DOM", "DOM.Iterable"],
    "module": "ESNext",
    "skipLibCheck": true,
    "moduleResolution": "bundler",
    "allowImportingTsExtensions": true,
    "resolveJsonModule": true,
    "isolatedModules": true,
    "noEmit": true,
    "jsx": "react-jsx",
    "strict": true,
    "noUnusedLocals": true,
    "noUnusedParameters": true,
    "noFallthroughCasesInSwitch": true
  },
  "include": ["src", "tests"],
  "exclude": ["node_modules"]
}
```

- [ ] **Step 5: Write `tailwind.config.js`**

```javascript
/** @type {import('tailwindcss').Config} */
export default {
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: { extend: {} },
  plugins: [],
};
```

- [ ] **Step 6: Write `index.html`**

```html
<!doctype html>
<html lang="en">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1.0" />
    <title>Orders Dashboard</title>
  </head>
  <body>
    <div id="root"></div>
    <script type="module" src="/src/main.tsx"></script>
  </body>
</html>
```

- [ ] **Step 7: Write `src/index.css`**

```css
@tailwind base;
@tailwind components;
@tailwind utilities;
```

- [ ] **Step 8: Write `tests/setup.ts`**

```typescript
import '@testing-library/jest-dom';
```

- [ ] **Step 9: Write `src/main.tsx`** (placeholder — updated in Task 13)

```typescript
import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import './index.css';
import App from './App';

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>
);
```

- [ ] **Step 10: Set up server package**

```bash
mkdir -p /Users/rajuroopani/Work6/experiments/orders-realtime/server/src
cd /Users/rajuroopani/Work6/experiments/orders-realtime/server
npm init -y
npm install express ws cors
npm install -D typescript @types/node @types/express @types/ws ts-node-dev
```

- [ ] **Step 11: Write `server/tsconfig.json`**

```json
{
  "compilerOptions": {
    "target": "ES2020",
    "module": "commonjs",
    "lib": ["ES2020"],
    "outDir": "./dist",
    "rootDir": "./src",
    "strict": true,
    "esModuleInterop": true,
    "skipLibCheck": true,
    "resolveJsonModule": true
  },
  "include": ["src"],
  "exclude": ["node_modules", "dist"]
}
```

- [ ] **Step 12: Write `server/package.json` scripts section**

Add to the generated package.json:
```json
{
  "scripts": {
    "dev": "ts-node-dev --respawn --transpile-only src/index.ts",
    "build": "tsc",
    "start": "node dist/index.js"
  }
}
```

- [ ] **Step 13: Verify client setup**

```bash
cd /Users/rajuroopani/Work6/experiments/orders-realtime
npm run test
```
Expected: 0 test files, no errors.

- [ ] **Step 14: Commit**

```bash
cd /Users/rajuroopani/Work6/experiments/orders-realtime
git add -A
git commit -m "chore: scaffold orders-realtime project"
```

---

### Task 2: Define shared types

**Files:**
- Create: `src/types/order.ts`

- [ ] **Step 1: Write `src/types/order.ts`**

```typescript
export type OrderStatus =
  | 'pending'
  | 'processing'
  | 'ready'
  | 'delivered'
  | 'cancelled';

export interface OrderItem {
  id: string;
  productName: string;
  quantity: number;
  unitPrice: number;
}

export interface Order {
  id: string;
  customerId: string;
  customerName: string;
  items: OrderItem[];
  totalPrice: number;
  status: OrderStatus;
  createdAt: string; // ISO-8601
  updatedAt: string; // ISO-8601
}

export type OrderEvent =
  | { type: 'ORDER_CREATED'; payload: Order }
  | { type: 'ORDER_UPDATED'; payload: Order }
  | { type: 'SNAPSHOT'; payload: Order[] };

export type ConnectionStatus =
  | 'connecting'
  | 'connected'
  | 'reconnecting'
  | 'disconnected'
  | 'error';

// Worker message types
export type WorkerInbound = { type: 'PROCESS_MESSAGE'; data: string };

export type WorkerOutbound =
  | { type: 'BATCH_READY'; orders: OrderEvent[] }
  | { type: 'PARSE_ERROR'; raw: string; error: string };
```

- [ ] **Step 2: Commit**

```bash
git add src/types/order.ts
git commit -m "feat: add domain types"
```

---

### Task 3: SortedList utility (TDD)

**Files:**
- Create: `tests/unit/sortedList.test.ts`
- Create: `src/utils/sortedList.ts`

- [ ] **Step 1: Write the failing tests**

```typescript
// tests/unit/sortedList.test.ts
import { describe, it, expect, beforeEach } from 'vitest';
import { SortedList } from '../../src/utils/sortedList';

const numCmp = (a: number, b: number) => a - b;

describe('SortedList', () => {
  let list: SortedList<number>;

  beforeEach(() => {
    list = new SortedList(numCmp);
  });

  describe('insert', () => {
    it('maintains sorted order on multiple inserts', () => {
      list.insert(5);
      list.insert(2);
      list.insert(8);
      list.insert(1);
      expect(list.toArray()).toEqual([1, 2, 5, 8]);
    });

    it('handles duplicate values', () => {
      list.insert(3);
      list.insert(3);
      list.insert(3);
      expect(list.toArray()).toEqual([3, 3, 3]);
      expect(list.size).toBe(3);
    });

    it('inserts into empty list', () => {
      list.insert(42);
      expect(list.toArray()).toEqual([42]);
    });
  });

  describe('remove', () => {
    it('removes the first matching element', () => {
      list.insert(1);
      list.insert(2);
      list.insert(3);
      const removed = list.remove((x) => x === 2);
      expect(removed).toBe(true);
      expect(list.toArray()).toEqual([1, 3]);
    });

    it('returns false when element not found', () => {
      list.insert(1);
      expect(list.remove((x) => x === 99)).toBe(false);
    });

    it('removes only one instance of a duplicate', () => {
      list.insert(5);
      list.insert(5);
      list.remove((x) => x === 5);
      expect(list.size).toBe(1);
    });
  });

  describe('range', () => {
    beforeEach(() => {
      [1, 3, 5, 7, 9, 11].forEach((n) => list.insert(n));
    });

    it('returns all elements within inclusive range', () => {
      expect(list.range(3, 9)).toEqual([3, 5, 7, 9]);
    });

    it('returns empty array when range has no matches', () => {
      expect(list.range(4, 4)).toEqual([]);
    });

    it('returns all elements when range covers everything', () => {
      expect(list.range(0, 100)).toEqual([1, 3, 5, 7, 9, 11]);
    });

    it('handles range with single exact match', () => {
      expect(list.range(5, 5)).toEqual([5]);
    });

    it('returns empty array on empty list', () => {
      const empty = new SortedList(numCmp);
      expect(empty.range(0, 100)).toEqual([]);
    });
  });

  describe('size', () => {
    it('tracks count correctly', () => {
      expect(list.size).toBe(0);
      list.insert(1);
      expect(list.size).toBe(1);
      list.remove((x) => x === 1);
      expect(list.size).toBe(0);
    });
  });
});
```

- [ ] **Step 2: Run tests — expect FAIL**

```bash
cd /Users/rajuroopani/Work6/experiments/orders-realtime
npx vitest run tests/unit/sortedList.test.ts
```
Expected: FAIL — `Cannot find module '../../src/utils/sortedList'`

- [ ] **Step 3: Implement `src/utils/sortedList.ts`**

```typescript
/**
 * Generic sorted array with binary-search insertion.
 *
 * Complexity:
 *   insert  — O(n): O(log n) binary search + O(n) splice
 *   remove  — O(n): O(n) linear scan via predicate + O(n) splice
 *   range   — O(log n + k): two binary bounds + slice
 */
export class SortedList<T> {
  private items: T[] = [];

  constructor(private readonly compareFn: (a: T, b: T) => number) {}

  insert(item: T): void {
    const pos = this.upperBound(item);
    this.items.splice(pos, 0, item);
  }

  /**
   * Removes the first element matching the predicate.
   * Returns true if an element was removed.
   *
   * The optional `hint` narrows the linear scan to a binary-bounded region:
   * if provided, the scan starts at lowerBound(hint) and ends at upperBound(hint),
   * matching the spec's "binary search to boundary, then linear scan within tier" behavior.
   * Without a hint, falls back to a full O(n) scan.
   */
  remove(predicate: (item: T) => boolean, hint?: T): boolean {
    let start = 0;
    let end = this.items.length;

    if (hint !== undefined) {
      start = this.lowerBound(hint);
      end = this.upperBound(hint);
    }

    for (let i = start; i < end; i++) {
      if (predicate(this.items[i])) {
        this.items.splice(i, 1);
        return true;
      }
    }
    return false;
  }

  /**
   * Returns all elements where compareFn(item, min) >= 0 and compareFn(item, max) <= 0.
   */
  range(min: T, max: T): T[] {
    const lo = this.lowerBound(min);
    const hi = this.upperBound(max);
    return this.items.slice(lo, hi);
  }

  get size(): number {
    return this.items.length;
  }

  toArray(): T[] {
    return [...this.items];
  }

  /** First position where items[pos] >= item */
  private lowerBound(item: T): number {
    let lo = 0;
    let hi = this.items.length;
    while (lo < hi) {
      const mid = (lo + hi) >>> 1;
      if (this.compareFn(this.items[mid], item) < 0) lo = mid + 1;
      else hi = mid;
    }
    return lo;
  }

  /** First position where items[pos] > item */
  private upperBound(item: T): number {
    let lo = 0;
    let hi = this.items.length;
    while (lo < hi) {
      const mid = (lo + hi) >>> 1;
      if (this.compareFn(this.items[mid], item) <= 0) lo = mid + 1;
      else hi = mid;
    }
    return lo;
  }
}
```

- [ ] **Step 4: Run tests — expect PASS**

```bash
npx vitest run tests/unit/sortedList.test.ts
```
Expected: All tests PASS.

- [ ] **Step 5: Commit**

```bash
git add src/utils/sortedList.ts tests/unit/sortedList.test.ts
git commit -m "feat: add SortedList utility with binary search"
```

---

### Task 4: PriceIndex utility (TDD)

**Files:**
- Create: `tests/unit/priceIndex.test.ts`
- Create: `src/utils/priceIndex.ts`

- [ ] **Step 1: Write the failing tests**

```typescript
// tests/unit/priceIndex.test.ts
import { describe, it, expect, beforeEach } from 'vitest';
import { PriceIndex } from '../../src/utils/priceIndex';

describe('PriceIndex', () => {
  let index: PriceIndex;

  beforeEach(() => {
    index = new PriceIndex();
  });

  describe('add', () => {
    it('adds entries and reports correct size', () => {
      index.add('a', 10);
      index.add('b', 20);
      expect(index.size).toBe(2);
    });
  });

  describe('remove', () => {
    it('removes existing entry by id + price', () => {
      index.add('a', 10);
      expect(index.remove('a', 10)).toBe(true);
      expect(index.size).toBe(0);
    });

    it('returns false when id not found', () => {
      index.add('a', 10);
      expect(index.remove('z', 10)).toBe(false);
    });

    it('returns false when price does not match', () => {
      index.add('a', 10);
      expect(index.remove('a', 99)).toBe(false);
    });

    it('removes correct entry when multiple orders share same price', () => {
      index.add('a', 10);
      index.add('b', 10);
      index.add('c', 10);
      index.remove('b', 10);
      const ids = index.range(10, 10).map((e) => e.id).sort();
      expect(ids).toEqual(['a', 'c']);
    });
  });

  describe('update', () => {
    it('moves entry to new price bucket', () => {
      index.add('a', 10);
      index.update('a', 10, 50);
      expect(index.range(5, 15).map((e) => e.id)).toEqual([]);
      expect(index.range(45, 55).map((e) => e.id)).toEqual(['a']);
    });

    it('size stays the same after update', () => {
      index.add('a', 10);
      index.update('a', 10, 50);
      expect(index.size).toBe(1);
    });
  });

  describe('range', () => {
    beforeEach(() => {
      index.add('cheap', 5);
      index.add('medium', 25);
      index.add('expensive', 100);
    });

    it('returns entries within inclusive range', () => {
      const ids = index.range(10, 50).map((e) => e.id);
      expect(ids).toEqual(['medium']);
    });

    it('includes boundary values', () => {
      const ids = index.range(5, 100).map((e) => e.id);
      expect(ids).toHaveLength(3);
    });

    it('returns empty when no entries in range', () => {
      expect(index.range(30, 50)).toEqual([]);
    });

    it('returns empty on empty index', () => {
      expect(new PriceIndex().range(0, 1000)).toEqual([]);
    });

    it('returns entries in ascending price order', () => {
      const prices = index.range(0, 1000).map((e) => e.price);
      expect(prices).toEqual([5, 25, 100]);
    });
  });
});
```

- [ ] **Step 2: Run tests — expect FAIL**

```bash
npx vitest run tests/unit/priceIndex.test.ts
```
Expected: FAIL — `Cannot find module '../../src/utils/priceIndex'`

- [ ] **Step 3: Implement `src/utils/priceIndex.ts`**

```typescript
import { SortedList } from './sortedList';

export interface PriceEntry {
  price: number;
  id: string;
}

/**
 * Sorted index of (price, id) pairs for O(log n + k) range queries.
 *
 * Backed by SortedList. Entries with identical prices are sorted by id.
 * remove() is O(m) where m = count of orders at that exact price tier.
 */
export class PriceIndex {
  private list = new SortedList<PriceEntry>(
    (a, b) => a.price !== b.price ? a.price - b.price : a.id.localeCompare(b.id)
  );

  add(id: string, price: number): void {
    this.list.insert({ price, id });
  }

  /**
   * Removes the entry matching both id and price.
   * Returns true if found and removed.
   *
   * Passes a hint to SortedList.remove so it binary-searches to the price
   * boundary first, then linear-scans only within that price tier — O(log n + m)
   * where m = orders at that exact price.
   */
  remove(id: string, price: number): boolean {
    return this.list.remove(
      (entry) => entry.id === id && entry.price === price,
      { price, id: '' } // hint: narrow scan to this price tier
    );
  }

  /**
   * Atomically moves an entry from oldPrice to newPrice.
   * Safe even if oldPrice === newPrice (no-op net effect).
   */
  update(id: string, oldPrice: number, newPrice: number): void {
    this.remove(id, oldPrice);
    this.add(id, newPrice);
  }

  /**
   * Returns all entries with price in [minPrice, maxPrice], in ascending price order.
   */
  range(minPrice: number, maxPrice: number): PriceEntry[] {
    return this.list.range(
      { price: minPrice, id: '' },
      { price: maxPrice, id: '\uFFFF' }
    );
  }

  get size(): number {
    return this.list.size;
  }
}
```

- [ ] **Step 4: Run tests — expect PASS**

```bash
npx vitest run tests/unit/priceIndex.test.ts
```
Expected: All tests PASS.

- [ ] **Step 5: Run all tests so far**

```bash
npx vitest run
```
Expected: All tests PASS.

- [ ] **Step 6: Commit**

```bash
git add src/utils/priceIndex.ts tests/unit/priceIndex.test.ts
git commit -m "feat: add PriceIndex for O(log n + k) range queries"
```

---

## Chunk 2: Mock Server + Worker + Store

### Task 5: Mock WebSocket server

**Files:**
- Create: `server/src/types.ts`
- Create: `server/src/orderGenerator.ts`
- Create: `server/src/index.ts`

- [ ] **Step 1: Write `server/src/types.ts`**

```typescript
// Mirror of client types — kept in sync manually (or shared via a monorepo package in production)
export type OrderStatus = 'pending' | 'processing' | 'ready' | 'delivered' | 'cancelled';

export interface OrderItem {
  id: string;
  productName: string;
  quantity: number;
  unitPrice: number;
}

export interface Order {
  id: string;
  customerId: string;
  customerName: string;
  items: OrderItem[];
  totalPrice: number;
  status: OrderStatus;
  createdAt: string;
  updatedAt: string;
}

export type OrderEvent =
  | { type: 'ORDER_CREATED'; payload: Order }
  | { type: 'ORDER_UPDATED'; payload: Order }
  | { type: 'SNAPSHOT'; payload: Order[] };
```

- [ ] **Step 2: Write `server/src/orderGenerator.ts`**

```typescript
import { Order, OrderItem, OrderStatus } from './types';

const CUSTOMER_NAMES = [
  'Alice Chen', 'Bob Martinez', 'Carol Williams', 'David Kim',
  'Emma Johnson', 'Frank Garcia', 'Grace Lee', 'Henry Brown',
];

const MENU_ITEMS = [
  { name: 'Burger', price: 12.99 },
  { name: 'Pizza', price: 15.99 },
  { name: 'Salad', price: 8.99 },
  { name: 'Fries', price: 4.99 },
  { name: 'Soda', price: 2.99 },
  { name: 'Wings', price: 11.99 },
  { name: 'Tacos', price: 9.99 },
  { name: 'Pasta', price: 13.99 },
];

const STATUSES: OrderStatus[] = ['pending', 'processing', 'ready', 'delivered', 'cancelled'];

let orderCounter = 0;

function randomInt(min: number, max: number): number {
  return Math.floor(Math.random() * (max - min + 1)) + min;
}

function randomElement<T>(arr: T[]): T {
  return arr[Math.floor(Math.random() * arr.length)];
}

function generateId(): string {
  return `ORD-${String(++orderCounter).padStart(6, '0')}`;
}

export function createRandomOrder(): Order {
  const itemCount = randomInt(1, 5);
  const items: OrderItem[] = Array.from({ length: itemCount }, (_, i) => {
    const menuItem = randomElement(MENU_ITEMS);
    const quantity = randomInt(1, 3);
    return {
      id: `item-${Date.now()}-${i}`,
      productName: menuItem.name,
      quantity,
      unitPrice: menuItem.price,
    };
  });

  const totalPrice = items.reduce(
    (sum, item) => sum + item.unitPrice * item.quantity,
    0
  );

  const now = new Date().toISOString();
  return {
    id: generateId(),
    customerId: `CUST-${randomInt(1000, 9999)}`,
    customerName: randomElement(CUSTOMER_NAMES),
    items,
    totalPrice: Math.round(totalPrice * 100) / 100,
    status: 'pending',
    createdAt: now,
    updatedAt: now,
  };
}

export function updateOrderStatus(order: Order): Order {
  const currentIdx = STATUSES.indexOf(order.status);
  const nextStatus = currentIdx < STATUSES.length - 1
    ? STATUSES[currentIdx + 1]
    : order.status;

  return {
    ...order,
    status: nextStatus,
    updatedAt: new Date().toISOString(),
  };
}
```

- [ ] **Step 3: Write `server/src/index.ts`**

```typescript
import express from 'express';
import { createServer } from 'http';
import { WebSocketServer, WebSocket } from 'ws';
import cors from 'cors';
import { Order, OrderEvent } from './types';
import { createRandomOrder, updateOrderStatus } from './orderGenerator';

const PORT = parseInt(process.env.PORT ?? '3001', 10);
const NEW_ORDER_INTERVAL_MS = parseInt(process.env.NEW_ORDER_INTERVAL_MS ?? '400', 10);
const UPDATE_INTERVAL_MS = parseInt(process.env.UPDATE_INTERVAL_MS ?? '600', 10);

// In-memory store of all orders
const orders = new Map<string, Order>();

// Seed with initial orders
for (let i = 0; i < 50; i++) {
  const order = createRandomOrder();
  orders.set(order.id, order);
}

const app = express();
app.use(cors());
app.use(express.json());

// REST fallback endpoint
app.get('/api/orders', (_req, res) => {
  res.json([...orders.values()]);
});

app.get('/api/health', (_req, res) => {
  res.json({ status: 'ok', orderCount: orders.size });
});

const server = createServer(app);
const wss = new WebSocketServer({ server, path: '/ws' });

function broadcast(event: OrderEvent): void {
  const message = JSON.stringify(event);
  wss.clients.forEach((client) => {
    if (client.readyState === WebSocket.OPEN) {
      client.send(message);
    }
  });
}

wss.on('connection', (ws) => {
  console.log(`Client connected. Total: ${wss.clients.size}`);

  // Send snapshot of existing orders immediately
  const snapshot: OrderEvent = {
    type: 'SNAPSHOT',
    payload: [...orders.values()],
  };
  ws.send(JSON.stringify(snapshot));

  ws.on('close', () => {
    console.log(`Client disconnected. Total: ${wss.clients.size}`);
  });

  ws.on('error', (err) => {
    console.error('WebSocket error:', err.message);
  });
});

// Stream new orders
setInterval(() => {
  const count = Math.floor(Math.random() * 4) + 2; // 2-5 per interval
  for (let i = 0; i < count; i++) {
    const order = createRandomOrder();
    orders.set(order.id, order);
    broadcast({ type: 'ORDER_CREATED', payload: order });
  }
}, NEW_ORDER_INTERVAL_MS);

// Stream order updates
setInterval(() => {
  const allOrders = [...orders.values()];
  const updateCount = Math.floor(Math.random() * 2) + 1;
  for (let i = 0; i < updateCount; i++) {
    const order = allOrders[Math.floor(Math.random() * allOrders.length)];
    if (!order) continue;
    const updated = updateOrderStatus(order);
    orders.set(updated.id, updated);
    broadcast({ type: 'ORDER_UPDATED', payload: updated });
  }
}, UPDATE_INTERVAL_MS);

server.listen(PORT, () => {
  console.log(`Orders server running on http://localhost:${PORT}`);
  console.log(`WebSocket endpoint: ws://localhost:${PORT}/ws`);
});
```

- [ ] **Step 4: Start the server and verify**

```bash
cd /Users/rajuroopani/Work6/experiments/orders-realtime/server
npm run dev
```
Expected: `Orders server running on http://localhost:3001`

In another terminal:
```bash
curl http://localhost:3001/api/health
```
Expected: `{"status":"ok","orderCount":50}`

- [ ] **Step 5: Commit**

```bash
cd /Users/rajuroopani/Work6/experiments/orders-realtime
git add server/
git commit -m "feat: add mock WebSocket order server"
```

---

### Task 6: Order Processor Worker (TDD)

**Files:**
- Create: `tests/unit/orderProcessor.test.ts`
- Create: `src/workers/orderProcessor.worker.ts`

Strategy: Extract the pure processing logic into exported functions so Vitest can test them directly without instantiating a Worker.

- [ ] **Step 1: Write the failing tests**

```typescript
// tests/unit/orderProcessor.test.ts
import { describe, it, expect } from 'vitest';
import {
  parseMessage,
  deduplicateBatch,
} from '../../src/workers/orderProcessor.worker';
import type { OrderEvent } from '../../src/types/order';

const makeCreatedEvent = (id: string, price: number): OrderEvent => ({
  type: 'ORDER_CREATED',
  payload: {
    id,
    customerId: 'c1',
    customerName: 'Test',
    items: [],
    totalPrice: price,
    status: 'pending',
    createdAt: '2026-01-01T00:00:00Z',
    updatedAt: '2026-01-01T00:00:00Z',
  },
});

const makeUpdatedEvent = (id: string, price: number): OrderEvent => ({
  ...makeCreatedEvent(id, price),
  type: 'ORDER_UPDATED',
});

describe('parseMessage', () => {
  it('parses a valid ORDER_CREATED event', () => {
    const event = makeCreatedEvent('1', 10);
    const result = parseMessage(JSON.stringify(event));
    expect(result).toEqual(event);
  });

  it('parses a valid SNAPSHOT event', () => {
    const snapshot: OrderEvent = {
      type: 'SNAPSHOT',
      payload: [makeCreatedEvent('1', 10).payload],
    };
    expect(parseMessage(JSON.stringify(snapshot))).toEqual(snapshot);
  });

  it('returns null for malformed JSON', () => {
    expect(parseMessage('not-json')).toBeNull();
  });

  it('returns null for JSON missing required type field', () => {
    expect(parseMessage(JSON.stringify({ payload: {} }))).toBeNull();
  });

  it('returns null for unknown event type', () => {
    expect(parseMessage(JSON.stringify({ type: 'UNKNOWN', payload: {} }))).toBeNull();
  });
});

describe('deduplicateBatch', () => {
  it('keeps only the last event for a given order id', () => {
    const batch = new Map<string, OrderEvent>();
    deduplicateBatch(batch, makeCreatedEvent('1', 10));
    deduplicateBatch(batch, makeUpdatedEvent('1', 20));
    deduplicateBatch(batch, makeUpdatedEvent('1', 30));
    expect(batch.size).toBe(1);
    const event = batch.get('1')!;
    expect(event.type).toBe('ORDER_UPDATED');
    expect((event.payload as { totalPrice: number }).totalPrice).toBe(30);
  });

  it('preserves distinct orders', () => {
    const batch = new Map<string, OrderEvent>();
    deduplicateBatch(batch, makeCreatedEvent('1', 10));
    deduplicateBatch(batch, makeCreatedEvent('2', 20));
    expect(batch.size).toBe(2);
  });

  it('handles SNAPSHOT events by keying on SNAPSHOT type', () => {
    const batch = new Map<string, OrderEvent>();
    const snapshot: OrderEvent = { type: 'SNAPSHOT', payload: [] };
    deduplicateBatch(batch, snapshot);
    expect(batch.size).toBe(1);
    expect(batch.has('__SNAPSHOT__')).toBe(true);
  });
});
```

- [ ] **Step 2: Run tests — expect FAIL**

```bash
npx vitest run tests/unit/orderProcessor.test.ts
```
Expected: FAIL — module not found.

- [ ] **Step 3: Implement `src/workers/orderProcessor.worker.ts`**

```typescript
import type { OrderEvent, WorkerInbound, WorkerOutbound } from '../types/order';

const VALID_TYPES = new Set(['ORDER_CREATED', 'ORDER_UPDATED', 'SNAPSHOT']);

/**
 * Parse and validate a raw WebSocket message string.
 * Returns the OrderEvent if valid, null if invalid.
 * Exported for unit testing.
 */
export function parseMessage(data: string): OrderEvent | null {
  try {
    const parsed = JSON.parse(data) as unknown;
    if (
      typeof parsed !== 'object' ||
      parsed === null ||
      !('type' in parsed) ||
      typeof (parsed as { type: unknown }).type !== 'string' ||
      !VALID_TYPES.has((parsed as { type: string }).type)
    ) {
      return null;
    }
    return parsed as OrderEvent;
  } catch {
    return null;
  }
}

/**
 * Insert event into the deduplication batch.
 * SNAPSHOT events are keyed by '__SNAPSHOT__'.
 * ORDER_CREATED / ORDER_UPDATED keyed by order id — last write wins.
 * Exported for unit testing.
 */
export function deduplicateBatch(
  batch: Map<string, OrderEvent>,
  event: OrderEvent
): void {
  if (event.type === 'SNAPSHOT') {
    batch.set('__SNAPSHOT__', event);
  } else {
    batch.set(event.payload.id, event);
  }
}

// ─── Worker message loop ──────────────────────────────────────────────────────
// (Only runs when this file is loaded as a Web Worker, not during unit tests)

const pendingBatch = new Map<string, OrderEvent>();
let flushTimer: ReturnType<typeof setTimeout> | null = null;

const FLUSH_INTERVAL_MS = 100;

function flush(): void {
  if (pendingBatch.size === 0) return;
  const orders = [...pendingBatch.values()];
  pendingBatch.clear();
  flushTimer = null;
  const msg: WorkerOutbound = { type: 'BATCH_READY', orders };
  self.postMessage(msg);
}

self.onmessage = (event: MessageEvent<WorkerInbound>) => {
  const { type, data } = event.data;
  if (type !== 'PROCESS_MESSAGE') return;

  const parsed = parseMessage(data);
  if (!parsed) {
    const err: WorkerOutbound = {
      type: 'PARSE_ERROR',
      raw: data,
      error: 'Invalid or unrecognized message format',
    };
    self.postMessage(err);
    return;
  }

  deduplicateBatch(pendingBatch, parsed);

  if (!flushTimer) {
    flushTimer = setTimeout(flush, FLUSH_INTERVAL_MS);
  }
};
```

- [ ] **Step 4: Run tests — expect PASS**

```bash
npx vitest run tests/unit/orderProcessor.test.ts
```
Expected: All tests PASS.

- [ ] **Step 5: Commit**

```bash
git add src/workers/orderProcessor.worker.ts tests/unit/orderProcessor.test.ts
git commit -m "feat: add order processor worker with parse/deduplicate logic"
```

---

### Task 7: Zustand Order Store (TDD)

**Files:**
- Create: `tests/unit/orderStore.test.ts`
- Create: `src/store/orderStore.ts`

**Design note:** `PriceIndex` lives as a module-level singleton outside Zustand state to avoid mutability detection issues. The Zustand store triggers re-renders by swapping the `ordersById` Map reference. `priceIndex` is always mutated in sync with `ordersById`.

- [ ] **Step 1: Write the failing tests**

```typescript
// tests/unit/orderStore.test.ts
import { describe, it, expect, beforeEach } from 'vitest';
import { createOrderStore } from '../../src/store/orderStore';
import type { Order, OrderEvent } from '../../src/types/order';

function makeOrder(id: string, price: number, status: Order['status'] = 'pending'): Order {
  return {
    id,
    customerId: 'c1',
    customerName: 'Test Customer',
    items: [{ id: 'i1', productName: 'Burger', quantity: 1, unitPrice: price }],
    totalPrice: price,
    status,
    createdAt: '2026-01-01T00:00:00Z',
    updatedAt: '2026-01-01T00:00:00Z',
  };
}

describe('OrderStore', () => {
  // Each test gets a fresh store instance to avoid state leakage
  let store: ReturnType<typeof createOrderStore>;

  beforeEach(() => {
    store = createOrderStore();
  });

  describe('ORDER_CREATED', () => {
    it('adds the order to ordersById', () => {
      store.getState().applyEvent({ type: 'ORDER_CREATED', payload: makeOrder('1', 10) });
      expect(store.getState().ordersById.has('1')).toBe(true);
    });

    it('makes order findable in price range', () => {
      store.getState().applyEvent({ type: 'ORDER_CREATED', payload: makeOrder('1', 25) });
      const results = store.getState().getFilteredOrders(20, 30);
      expect(results.map((o) => o.id)).toContain('1');
    });

    it('idempotent — applying same id twice keeps one entry', () => {
      const event: OrderEvent = { type: 'ORDER_CREATED', payload: makeOrder('1', 10) };
      store.getState().applyEvent(event);
      store.getState().applyEvent(event);
      expect(store.getState().ordersById.size).toBe(1);
    });
  });

  describe('ORDER_UPDATED', () => {
    it('updates the order in ordersById', () => {
      store.getState().applyEvent({ type: 'ORDER_CREATED', payload: makeOrder('1', 10) });
      store.getState().applyEvent({
        type: 'ORDER_UPDATED',
        payload: makeOrder('1', 10, 'delivered'),
      });
      expect(store.getState().ordersById.get('1')!.status).toBe('delivered');
    });

    it('re-indexes price when totalPrice changes', () => {
      store.getState().applyEvent({ type: 'ORDER_CREATED', payload: makeOrder('1', 10) });
      store.getState().applyEvent({ type: 'ORDER_UPDATED', payload: makeOrder('1', 50) });

      expect(store.getState().getFilteredOrders(5, 15)).toHaveLength(0);
      expect(store.getState().getFilteredOrders(45, 55).map((o) => o.id)).toContain('1');
    });

    it('price index size stays at 1 after update', () => {
      store.getState().applyEvent({ type: 'ORDER_CREATED', payload: makeOrder('1', 10) });
      store.getState().applyEvent({ type: 'ORDER_UPDATED', payload: makeOrder('1', 50) });
      expect(store.getState().getPriceIndexSize()).toBe(1);
    });
  });

  describe('SNAPSHOT', () => {
    it('bulk-loads all orders', () => {
      const event: OrderEvent = {
        type: 'SNAPSHOT',
        payload: [makeOrder('1', 10), makeOrder('2', 20), makeOrder('3', 30)],
      };
      store.getState().applyBatch([event]);
      expect(store.getState().ordersById.size).toBe(3);
    });

    it('makes all snapshot orders queryable by price', () => {
      const event: OrderEvent = {
        type: 'SNAPSHOT',
        payload: [makeOrder('1', 10), makeOrder('2', 20), makeOrder('3', 30)],
      };
      store.getState().applyBatch([event]);
      const results = store.getState().getFilteredOrders(15, 25);
      expect(results.map((o) => o.id)).toEqual(['2']);
    });
  });

  describe('getFilteredOrders', () => {
    beforeEach(() => {
      ['1', '2', '3', '4', '5'].forEach((id, i) => {
        store.getState().applyEvent({
          type: 'ORDER_CREATED',
          payload: makeOrder(id, (i + 1) * 10),
        });
      });
    });

    it('returns orders in price range', () => {
      const results = store.getState().getFilteredOrders(20, 40);
      expect(results.map((o) => o.totalPrice).sort()).toEqual([20, 30, 40]);
    });

    it('returns empty array for range with no matches', () => {
      expect(store.getState().getFilteredOrders(99, 100)).toHaveLength(0);
    });
  });

  describe('connectionStatus', () => {
    it('defaults to disconnected', () => {
      expect(store.getState().connectionStatus).toBe('disconnected');
    });

    it('updates via setConnectionStatus', () => {
      store.getState().setConnectionStatus('connected');
      expect(store.getState().connectionStatus).toBe('connected');
    });
  });

  describe('parseErrorCount', () => {
    it('starts at 0 and increments', () => {
      expect(store.getState().parseErrorCount).toBe(0);
      store.getState().incrementParseErrors();
      expect(store.getState().parseErrorCount).toBe(1);
    });
  });
});
```

- [ ] **Step 2: Run tests — expect FAIL**

```bash
npx vitest run tests/unit/orderStore.test.ts
```
Expected: FAIL — module not found.

- [ ] **Step 3: Implement `src/store/orderStore.ts`**

```typescript
import { createStore } from 'zustand/vanilla';
import type { Order, OrderEvent, ConnectionStatus } from '../types/order';
import { PriceIndex } from '../utils/priceIndex';

export interface OrderStoreState {
  ordersById: Map<string, Order>;
  connectionStatus: ConnectionStatus;
  parseErrorCount: number;
  recentTimestamps: number[];

  applyEvent: (event: OrderEvent) => void;
  applyBatch: (events: OrderEvent[]) => void;
  setConnectionStatus: (status: ConnectionStatus) => void;
  incrementParseErrors: () => void;
  resetParseErrors: () => void;

  // Queries (computed on read — priceIndex is the source of truth for ordering)
  getFilteredOrders: (minPrice: number, maxPrice: number) => Order[];
  getPriceIndexSize: () => number;
}

/**
 * Factory function — returns a fresh store instance.
 * Use createOrderStore() in tests to avoid shared state between tests.
 * Use the default singleton `useOrderStore` in the app.
 */
export function createOrderStore() {
  // PriceIndex lives outside Zustand state: it's a mutable class and
  // Zustand can't detect mutations to class instances. We keep it in sync
  // manually within every action that modifies ordersById.
  const priceIndex = new PriceIndex();

  return createStore<OrderStoreState>()((set, get) => ({
    ordersById: new Map(),
    connectionStatus: 'disconnected',
    parseErrorCount: 0,
    recentTimestamps: [],

    applyEvent: (event: OrderEvent) => {
      if (event.type === 'SNAPSHOT') {
        // Delegate to applyBatch for snapshot handling
        get().applyBatch([event]);
        return;
      }

      const { ordersById } = get();
      const newMap = new Map(ordersById);

      if (event.type === 'ORDER_CREATED') {
        const order = event.payload;
        if (!newMap.has(order.id)) {
          priceIndex.add(order.id, order.totalPrice);
        }
        newMap.set(order.id, order);
      } else if (event.type === 'ORDER_UPDATED') {
        const order = event.payload;
        const existing = newMap.get(order.id);
        if (existing) {
          priceIndex.update(order.id, existing.totalPrice, order.totalPrice);
        } else {
          priceIndex.add(order.id, order.totalPrice);
        }
        newMap.set(order.id, order);
      }

      const now = Date.now();
      set((state) => ({
        ordersById: newMap,
        recentTimestamps: [
          ...state.recentTimestamps.filter((t) => now - t < 10_000),
          now,
        ].slice(-100),
      }));
    },

    applyBatch: (events: OrderEvent[]) => {
      const { ordersById } = get();
      const newMap = new Map(ordersById);
      let eventCount = 0;

      for (const event of events) {
        if (event.type === 'SNAPSHOT') {
          for (const order of event.payload) {
            if (!newMap.has(order.id)) {
              priceIndex.add(order.id, order.totalPrice);
            }
            newMap.set(order.id, order);
            eventCount++;
          }
        } else if (event.type === 'ORDER_CREATED') {
          const order = event.payload;
          if (!newMap.has(order.id)) {
            priceIndex.add(order.id, order.totalPrice);
          }
          newMap.set(order.id, order);
          eventCount++;
        } else if (event.type === 'ORDER_UPDATED') {
          const order = event.payload;
          const existing = newMap.get(order.id);
          if (existing) {
            priceIndex.update(order.id, existing.totalPrice, order.totalPrice);
          } else {
            priceIndex.add(order.id, order.totalPrice);
          }
          newMap.set(order.id, order);
          eventCount++;
        }
      }

      const now = Date.now();
      set((state) => ({
        ordersById: newMap,
        recentTimestamps: [
          ...state.recentTimestamps.filter((t) => now - t < 10_000),
          ...Array(eventCount).fill(now),
        ].slice(-100),
      }));
    },

    setConnectionStatus: (status) => set({ connectionStatus: status }),

    incrementParseErrors: () =>
      set((state) => ({ parseErrorCount: state.parseErrorCount + 1 })),

    resetParseErrors: () => set({ parseErrorCount: 0 }),

    getFilteredOrders: (minPrice, maxPrice) => {
      const { ordersById } = get();
      return priceIndex
        .range(minPrice, maxPrice)
        .map((entry) => ordersById.get(entry.id))
        .filter((o): o is Order => o !== undefined);
    },

    getPriceIndexSize: () => priceIndex.size,
  }));
}

// App-wide singleton — import this in hooks and components
import { useStore } from 'zustand';

const storeInstance = createOrderStore();

export const useOrderStore = <T>(selector: (state: OrderStoreState) => T) =>
  useStore(storeInstance, selector);

export const orderStoreApi = storeInstance;
```

- [ ] **Step 4: Run tests — expect PASS**

```bash
npx vitest run tests/unit/orderStore.test.ts
```
Expected: All tests PASS.

- [ ] **Step 5: Run all unit tests**

```bash
npx vitest run tests/unit/
```
Expected: All tests PASS.

- [ ] **Step 6: Commit**

```bash
git add src/store/orderStore.ts tests/unit/orderStore.test.ts
git commit -m "feat: add Zustand order store with Map + PriceIndex"
```

---

## Chunk 3: Services + Hooks + Components

### Task 8: WebSocket Service

**Files:**
- Create: `src/services/websocketService.ts`

- [ ] **Step 1: Write `src/services/websocketService.ts`**

```typescript
import type { ConnectionStatus } from '../types/order';

export interface WebSocketHandlers {
  onMessage: (data: string) => void;
  onStatusChange: (status: ConnectionStatus) => void;
}

const BACKOFF_DELAYS_MS = [1_000, 2_000, 4_000, 8_000, 16_000];

/**
 * Manages a WebSocket connection with automatic exponential-backoff reconnection.
 * Emits raw message strings to the caller — parsing happens in the worker.
 */
export class WebSocketService {
  private ws: WebSocket | null = null;
  private handlers: WebSocketHandlers | null = null;
  private reconnectAttempts = 0;
  private reconnectTimer: ReturnType<typeof setTimeout> | null = null;
  private intentionallyClosed = false;

  connect(url: string, handlers: WebSocketHandlers): void {
    this.handlers = handlers;
    this.intentionallyClosed = false;
    this.openConnection(url);
  }

  disconnect(): void {
    this.intentionallyClosed = true;
    this.clearReconnectTimer();
    this.ws?.close();
    this.ws = null;
  }

  private openConnection(url: string): void {
    this.handlers?.onStatusChange(
      this.reconnectAttempts === 0 ? 'connecting' : 'reconnecting'
    );

    try {
      this.ws = new WebSocket(url);
    } catch {
      this.scheduleReconnect(url);
      return;
    }

    this.ws.onopen = () => {
      this.reconnectAttempts = 0;
      this.handlers?.onStatusChange('connected');
    };

    this.ws.onmessage = (event: MessageEvent<string>) => {
      this.handlers?.onMessage(event.data);
    };

    this.ws.onclose = () => {
      if (this.intentionallyClosed) {
        this.handlers?.onStatusChange('disconnected');
        return;
      }
      this.scheduleReconnect(url);
    };

    this.ws.onerror = () => {
      // onclose always fires after onerror — let it handle reconnection
    };
  }

  private scheduleReconnect(url: string): void {
    if (this.reconnectAttempts >= BACKOFF_DELAYS_MS.length) {
      this.handlers?.onStatusChange('error');
      return;
    }

    const delay = BACKOFF_DELAYS_MS[this.reconnectAttempts];
    this.reconnectAttempts++;
    this.handlers?.onStatusChange('reconnecting');

    this.reconnectTimer = setTimeout(() => {
      this.openConnection(url);
    }, delay);
  }

  private clearReconnectTimer(): void {
    if (this.reconnectTimer !== null) {
      clearTimeout(this.reconnectTimer);
      this.reconnectTimer = null;
    }
  }
}
```

- [ ] **Step 2: Commit**

```bash
git add src/services/websocketService.ts
git commit -m "feat: add WebSocket service with exponential backoff reconnection"
```

---

### Task 9: Hooks

**Files:**
- Create: `src/hooks/useWebSocket.ts`
- Create: `src/hooks/useOrderSearch.ts`
- Create: `src/hooks/useThroughput.ts`

- [ ] **Step 1: Write `src/hooks/useWebSocket.ts`**

```typescript
import { useEffect, useRef, useTransition } from 'react';
import { WebSocketService } from '../services/websocketService';
import { orderStoreApi } from '../store/orderStore';
import type { WorkerInbound, WorkerOutbound, OrderEvent } from '../types/order';

const WS_URL = import.meta.env.VITE_WS_URL ?? 'ws://localhost:3001/ws';

/**
 * Connects the WebSocket service to the Web Worker to the Zustand store.
 * Must be mounted once at the App level.
 */
export function useWebSocket(): void {
  const serviceRef = useRef<WebSocketService | null>(null);
  const workerRef = useRef<Worker | null>(null);
  const [, startTransition] = useTransition();

  useEffect(() => {
    // Instantiate worker
    const worker = new Worker(
      new URL('../workers/orderProcessor.worker.ts', import.meta.url),
      { type: 'module' }
    );
    workerRef.current = worker;

    // Worker → store
    worker.onmessage = (event: MessageEvent<WorkerOutbound>) => {
      const msg = event.data;
      if (msg.type === 'BATCH_READY') {
        startTransition(() => {
          orderStoreApi.getState().applyBatch(msg.orders as OrderEvent[]);
        });
      } else if (msg.type === 'PARSE_ERROR') {
        console.error('[Worker] Parse error:', msg.error, '| raw:', msg.raw.slice(0, 100));
        orderStoreApi.getState().incrementParseErrors();
      }
    };

    // WebSocket → worker
    const service = new WebSocketService();
    serviceRef.current = service;

    service.connect(WS_URL, {
      onMessage: (data) => {
        const msg: WorkerInbound = { type: 'PROCESS_MESSAGE', data };
        worker.postMessage(msg);
      },
      onStatusChange: (status) => {
        orderStoreApi.getState().setConnectionStatus(status);
      },
    });

    return () => {
      service.disconnect();
      worker.terminate();
    };
  }, []);
}
```

- [ ] **Step 2: Write `src/hooks/useOrderSearch.ts`**

```typescript
import { useDeferredValue, useMemo } from 'react';
import { useOrderStore } from '../store/orderStore';
import type { Order } from '../types/order';

interface UseOrderSearchOptions {
  minPrice: number;
  maxPrice: number;
}

interface UseOrderSearchResult {
  orders: Order[];
  totalFiltered: number;
}

/**
 * Returns orders filtered by price range.
 * Uses useDeferredValue so the list re-render is non-blocking —
 * price inputs stay responsive even while 10k+ rows re-render.
 */
export function useOrderSearch({
  minPrice,
  maxPrice,
}: UseOrderSearchOptions): UseOrderSearchResult {
  const ordersById = useOrderStore((s) => s.ordersById);
  const getFilteredOrders = useOrderStore((s) => s.getFilteredOrders);

  // Defer the price filter so typing in the inputs doesn't stall
  const deferredMin = useDeferredValue(minPrice);
  const deferredMax = useDeferredValue(maxPrice);

  const orders = useMemo(
    () => getFilteredOrders(deferredMin, deferredMax),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [ordersById, deferredMin, deferredMax]
  );

  return { orders, totalFiltered: orders.length };
}
```

- [ ] **Step 3: Write `src/hooks/useThroughput.ts`**

```typescript
import { useEffect, useState } from 'react';
import { useOrderStore } from '../store/orderStore';

const WINDOW_MS = 5_000;
const POLL_INTERVAL_MS = 1_000;

/**
 * Computes orders/sec as a 5-second rolling average.
 * Recalculates on a 1-second interval.
 */
export function useThroughput(): number {
  const recentTimestamps = useOrderStore((s) => s.recentTimestamps);
  const [throughput, setThroughput] = useState(0);

  useEffect(() => {
    const calculate = () => {
      const now = Date.now();
      const count = recentTimestamps.filter((t) => now - t <= WINDOW_MS).length;
      setThroughput(Math.round((count / WINDOW_MS) * 1_000));
    };

    calculate();
    const id = setInterval(calculate, POLL_INTERVAL_MS);
    return () => clearInterval(id);
  }, [recentTimestamps]);

  return throughput;
}
```

- [ ] **Step 4: Commit**

```bash
git add src/hooks/
git commit -m "feat: add useWebSocket, useOrderSearch, useThroughput hooks"
```

---

### Task 10: Components

**Files:**
- Create: `src/components/ConnectionStatus.tsx`
- Create: `src/components/StatsPanel.tsx`
- Create: `src/components/OrderFilters.tsx`
- Create: `src/components/OrderCard.tsx`
- Create: `src/components/OrderList.tsx`

- [ ] **Step 1: Write `src/components/ConnectionStatus.tsx`**

```typescript
import { useOrderStore } from '../store/orderStore';
import type { ConnectionStatus as Status } from '../types/order';

const CONFIG: Record<Status, { dot: string; label: string; bg: string }> = {
  connected:    { dot: 'bg-green-500',  label: 'Connected',    bg: 'bg-green-50 border-green-200' },
  connecting:   { dot: 'bg-yellow-400', label: 'Connecting…',  bg: 'bg-yellow-50 border-yellow-200' },
  reconnecting: { dot: 'bg-orange-400', label: 'Reconnecting…',bg: 'bg-orange-50 border-orange-200' },
  disconnected: { dot: 'bg-gray-400',   label: 'Disconnected', bg: 'bg-gray-50 border-gray-200' },
  error:        { dot: 'bg-red-500',    label: 'Connection failed', bg: 'bg-red-50 border-red-200' },
};

export function ConnectionStatus() {
  const status = useOrderStore((s) => s.connectionStatus);
  const parseErrors = useOrderStore((s) => s.parseErrorCount);
  const cfg = CONFIG[status];

  return (
    <div className={`flex items-center gap-2 px-3 py-1.5 rounded-lg border text-sm font-medium ${cfg.bg}`}>
      <span className={`h-2 w-2 rounded-full ${cfg.dot} ${status === 'connecting' || status === 'reconnecting' ? 'animate-pulse' : ''}`} />
      <span>{cfg.label}</span>
      {parseErrors > 0 && (
        <span className="ml-2 text-xs text-red-600">({parseErrors} parse errors)</span>
      )}
    </div>
  );
}
```

- [ ] **Step 2: Write `src/components/StatsPanel.tsx`**

```typescript
import { useOrderStore } from '../store/orderStore';
import { useThroughput } from '../hooks/useThroughput';

function StatCard({ label, value }: { label: string; value: string }) {
  return (
    <div className="flex flex-col items-center px-6 py-3 bg-white rounded-lg border border-gray-200 shadow-sm">
      <span className="text-2xl font-bold text-gray-900">{value}</span>
      <span className="text-xs text-gray-500 mt-0.5">{label}</span>
    </div>
  );
}

export function StatsPanel() {
  const ordersById = useOrderStore((s) => s.ordersById);
  const throughput = useThroughput();

  const total = ordersById.size;
  const avgPrice =
    total === 0
      ? 0
      : [...ordersById.values()].reduce((sum, o) => sum + o.totalPrice, 0) / total;

  return (
    <div className="flex gap-3 flex-wrap">
      <StatCard label="Total Orders" value={total.toLocaleString()} />
      <StatCard label="Avg Price" value={`$${avgPrice.toFixed(2)}`} />
      <StatCard label="Throughput" value={`${throughput}/sec`} />
    </div>
  );
}
```

- [ ] **Step 3: Write `src/components/OrderFilters.tsx`**

```typescript
interface OrderFiltersProps {
  minPrice: number;
  maxPrice: number;
  resultCount: number;
  onMinChange: (value: number) => void;
  onMaxChange: (value: number) => void;
}

export function OrderFilters({
  minPrice,
  maxPrice,
  resultCount,
  onMinChange,
  onMaxChange,
}: OrderFiltersProps) {
  return (
    <div className="flex items-center gap-4 flex-wrap">
      <label className="flex items-center gap-2 text-sm text-gray-700">
        Min Price
        <input
          type="number"
          min={0}
          value={minPrice === 0 ? '' : minPrice}
          placeholder="0"
          onChange={(e) => onMinChange(Number(e.target.value) || 0)}
          className="w-24 rounded-md border border-gray-300 px-2 py-1 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
        />
      </label>
      <label className="flex items-center gap-2 text-sm text-gray-700">
        Max Price
        <input
          type="number"
          min={0}
          value={maxPrice === Infinity ? '' : maxPrice}
          placeholder="∞"
          onChange={(e) =>
            onMaxChange(e.target.value === '' ? Infinity : Number(e.target.value))
          }
          className="w-24 rounded-md border border-gray-300 px-2 py-1 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
        />
      </label>
      <span className="text-sm text-gray-500">
        {resultCount.toLocaleString()} results
      </span>
    </div>
  );
}
```

- [ ] **Step 4: Write `src/components/OrderCard.tsx`**

```typescript
import { memo } from 'react';
import type { Order, OrderStatus } from '../types/order';

const STATUS_STYLES: Record<OrderStatus, string> = {
  pending:    'bg-yellow-100 text-yellow-800',
  processing: 'bg-blue-100 text-blue-800',
  ready:      'bg-purple-100 text-purple-800',
  delivered:  'bg-green-100 text-green-800',
  cancelled:  'bg-red-100 text-red-800',
};

function formatRelativeTime(iso: string): string {
  const diff = Date.now() - new Date(iso).getTime();
  if (diff < 60_000) return `${Math.floor(diff / 1_000)}s ago`;
  if (diff < 3_600_000) return `${Math.floor(diff / 60_000)}m ago`;
  return `${Math.floor(diff / 3_600_000)}h ago`;
}

interface OrderCardProps {
  order: Order;
}

export const OrderCard = memo(function OrderCard({ order }: OrderCardProps) {
  const itemCount = order.items.reduce((sum, i) => sum + i.quantity, 0);

  return (
    <div className="flex items-center gap-4 px-4 py-3 bg-white border-b border-gray-100 hover:bg-gray-50 transition-colors">
      <span className="font-mono text-xs text-gray-400 w-28 shrink-0 truncate">
        {order.id}
      </span>
      <span className="text-sm font-medium text-gray-900 w-36 truncate">
        {order.customerName}
      </span>
      <span className="text-sm text-gray-500 w-20 shrink-0">
        {itemCount} {itemCount === 1 ? 'item' : 'items'}
      </span>
      <span className="text-sm font-bold text-gray-900 w-20 shrink-0 text-right">
        ${order.totalPrice.toFixed(2)}
      </span>
      <span
        className={`text-xs px-2 py-0.5 rounded-full font-medium w-24 text-center ${STATUS_STYLES[order.status]}`}
      >
        {order.status}
      </span>
      <span className="text-xs text-gray-400 ml-auto shrink-0">
        {formatRelativeTime(order.updatedAt)}
      </span>
    </div>
  );
});
```

- [ ] **Step 5: Write `src/components/OrderList.tsx`**

```typescript
import { useRef } from 'react';
import { useVirtualizer } from '@tanstack/react-virtual';
import type { Order } from '../types/order';
import { OrderCard } from './OrderCard';

interface OrderListProps {
  orders: Order[];
}

const ROW_HEIGHT = 56; // px — must match OrderCard rendered height

export function OrderList({ orders }: OrderListProps) {
  const parentRef = useRef<HTMLDivElement>(null);

  const virtualizer = useVirtualizer({
    count: orders.length,
    getScrollElement: () => parentRef.current,
    estimateSize: () => ROW_HEIGHT,
    overscan: 5,
  });

  if (orders.length === 0) {
    return (
      <div className="flex items-center justify-center h-48 text-gray-400 text-sm">
        No orders match the current filter
      </div>
    );
  }

  return (
    <div
      ref={parentRef}
      className="overflow-auto flex-1 border border-gray-200 rounded-lg bg-white"
      style={{ height: 'calc(100vh - 220px)' }}
    >
      <div style={{ height: `${virtualizer.getTotalSize()}px`, position: 'relative' }}>
        {virtualizer.getVirtualItems().map((virtualRow) => {
          const order = orders[virtualRow.index];
          return (
            <div
              key={order.id}
              style={{
                position: 'absolute',
                top: 0,
                left: 0,
                width: '100%',
                height: `${virtualRow.size}px`,
                transform: `translateY(${virtualRow.start}px)`,
              }}
            >
              <OrderCard order={order} />
            </div>
          );
        })}
      </div>
    </div>
  );
}
```

- [ ] **Step 6: Commit**

```bash
git add src/components/
git commit -m "feat: add all dashboard components"
```

---

### Task 11: App wiring

**Files:**
- Modify: `src/App.tsx`

- [ ] **Step 1: Write `src/App.tsx`**

```typescript
import { useState } from 'react';
import { useWebSocket } from './hooks/useWebSocket';
import { useOrderSearch } from './hooks/useOrderSearch';
import { ConnectionStatus } from './components/ConnectionStatus';
import { StatsPanel } from './components/StatsPanel';
import { OrderFilters } from './components/OrderFilters';
import { OrderList } from './components/OrderList';

export default function App() {
  const [minPrice, setMinPrice] = useState(0);
  const [maxPrice, setMaxPrice] = useState(Infinity);

  // Connects WebSocket → Worker → Store (runs for app lifetime)
  useWebSocket();

  const { orders, totalFiltered } = useOrderSearch({ minPrice, maxPrice });

  return (
    <div className="min-h-screen bg-gray-50">
      <div className="max-w-6xl mx-auto px-4 py-6 flex flex-col gap-4">
        {/* Header */}
        <div className="flex items-center justify-between">
          <h1 className="text-2xl font-bold text-gray-900">Orders Dashboard</h1>
          <ConnectionStatus />
        </div>

        {/* Stats */}
        <StatsPanel />

        {/* Filters */}
        <div className="bg-white rounded-lg border border-gray-200 px-4 py-3">
          <OrderFilters
            minPrice={minPrice}
            maxPrice={maxPrice}
            resultCount={totalFiltered}
            onMinChange={setMinPrice}
            onMaxChange={setMaxPrice}
          />
        </div>

        {/* Virtual list */}
        <OrderList orders={orders} />
      </div>
    </div>
  );
}
```

- [ ] **Step 2: Start the server and run the app**

Terminal 1:
```bash
cd /Users/rajuroopani/Work6/experiments/orders-realtime/server
npm run dev
```

Terminal 2:
```bash
cd /Users/rajuroopani/Work6/experiments/orders-realtime
npm run dev
```

Open `http://localhost:5173`. Expected: Dashboard loads, connection status turns green, orders stream in, price filters work.

- [ ] **Step 3: Commit**

```bash
git add src/App.tsx
git commit -m "feat: wire App with all hooks and components"
```

---

## Chunk 4: Integration Tests + Final

### Task 12: Integration Tests

**Files:**
- Create: `tests/integration/orderFlow.test.tsx`

- [ ] **Step 1: Write integration tests**

```typescript
// tests/integration/orderFlow.test.tsx
import { describe, it, expect, beforeEach, vi, afterEach } from 'vitest';
import { render, screen, act } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { createOrderStore } from '../../src/store/orderStore';
import type { Order, OrderEvent } from '../../src/types/order';

// ─── Helpers ─────────────────────────────────────────────────────────────────

function makeOrder(id: string, price: number, name = 'Test User'): Order {
  return {
    id,
    customerId: 'c1',
    customerName: name,
    items: [{ id: 'i1', productName: 'Burger', quantity: 1, unitPrice: price }],
    totalPrice: price,
    status: 'pending',
    createdAt: new Date().toISOString(),
    updatedAt: new Date().toISOString(),
  };
}

// ─── Store integration ────────────────────────────────────────────────────────

describe('Store: batch event processing', () => {
  let store: ReturnType<typeof createOrderStore>;

  beforeEach(() => {
    store = createOrderStore();
  });

  it('processes a mixed batch of CREATE and UPDATE events correctly', () => {
    const events: OrderEvent[] = [
      { type: 'ORDER_CREATED', payload: makeOrder('1', 10) },
      { type: 'ORDER_CREATED', payload: makeOrder('2', 20) },
      { type: 'ORDER_UPDATED', payload: makeOrder('1', 50) }, // price change
    ];

    store.getState().applyBatch(events);

    expect(store.getState().ordersById.size).toBe(2);
    expect(store.getState().ordersById.get('1')!.totalPrice).toBe(50);

    // Old price removed, new price queryable
    expect(store.getState().getFilteredOrders(5, 15)).toHaveLength(0);
    expect(store.getState().getFilteredOrders(45, 55).map((o) => o.id)).toContain('1');
  });

  it('snapshot followed by updates integrates correctly', () => {
    const snapshot: OrderEvent = {
      type: 'SNAPSHOT',
      payload: [makeOrder('1', 10), makeOrder('2', 30)],
    };
    store.getState().applyBatch([snapshot]);

    store.getState().applyEvent({ type: 'ORDER_CREATED', payload: makeOrder('3', 20) });
    store.getState().applyEvent({ type: 'ORDER_UPDATED', payload: makeOrder('2', 15) });

    expect(store.getState().ordersById.size).toBe(3);
    // All three in range 5-25
    expect(store.getState().getFilteredOrders(5, 25)).toHaveLength(3);
  });
});

// ─── Price filter component integration ──────────────────────────────────────

import { useState } from 'react';
import { OrderFilters } from '../../src/components/OrderFilters';
import { OrderList } from '../../src/components/OrderList';

function FilteredOrdersHarness({ orders }: { orders: Order[] }) {
  const [min, setMin] = useState(0);
  const [max, setMax] = useState(Infinity);

  const filtered = orders.filter(
    (o) => o.totalPrice >= min && o.totalPrice <= max
  );

  return (
    <div>
      <OrderFilters
        minPrice={min}
        maxPrice={max}
        resultCount={filtered.length}
        onMinChange={setMin}
        onMaxChange={setMax}
      />
      <OrderList orders={filtered} />
    </div>
  );
}

describe('OrderFilters + OrderList integration', () => {
  it('shows all orders when no filter applied', () => {
    const orders = [makeOrder('1', 10), makeOrder('2', 50), makeOrder('3', 100)];
    render(<FilteredOrdersHarness orders={orders} />);
    expect(screen.getByText('3 results')).toBeInTheDocument();
  });

  it('filters orders by min price', async () => {
    const user = userEvent.setup();
    const orders = [makeOrder('1', 10), makeOrder('2', 50), makeOrder('3', 100)];
    render(<FilteredOrdersHarness orders={orders} />);

    const minInput = screen.getByLabelText(/min price/i);
    await user.clear(minInput);
    await user.type(minInput, '40');

    expect(screen.getByText('2 results')).toBeInTheDocument();
  });

  it('filters orders by max price', async () => {
    const user = userEvent.setup();
    const orders = [makeOrder('1', 10), makeOrder('2', 50), makeOrder('3', 100)];
    render(<FilteredOrdersHarness orders={orders} />);

    const maxInput = screen.getByLabelText(/max price/i);
    await user.clear(maxInput);
    await user.type(maxInput, '60');

    expect(screen.getByText('2 results')).toBeInTheDocument();
  });

  it('shows "No orders" message when filter excludes all', async () => {
    const user = userEvent.setup();
    const orders = [makeOrder('1', 10), makeOrder('2', 50)];
    render(<FilteredOrdersHarness orders={orders} />);

    const minInput = screen.getByLabelText(/min price/i);
    await user.type(minInput, '999');

    expect(screen.getByText(/no orders match/i)).toBeInTheDocument();
  });
});

// ─── ConnectionStatus integration ────────────────────────────────────────────

import { ConnectionStatus } from '../../src/components/ConnectionStatus';
import { orderStoreApi } from '../../src/store/orderStore';

// NOTE: ConnectionStatus reads from the singleton store.
// We directly manipulate it here to simulate status changes.
describe('ConnectionStatus', () => {
  afterEach(() => {
    orderStoreApi.getState().setConnectionStatus('disconnected');
    orderStoreApi.getState().resetParseErrors();
  });

  it('shows connected state', () => {
    act(() => orderStoreApi.getState().setConnectionStatus('connected'));
    render(<ConnectionStatus />);
    expect(screen.getByText('Connected')).toBeInTheDocument();
  });

  it('shows reconnecting state', () => {
    act(() => orderStoreApi.getState().setConnectionStatus('reconnecting'));
    render(<ConnectionStatus />);
    expect(screen.getByText('Reconnecting…')).toBeInTheDocument();
  });

  it('shows error state', () => {
    act(() => orderStoreApi.getState().setConnectionStatus('error'));
    render(<ConnectionStatus />);
    expect(screen.getByText('Connection failed')).toBeInTheDocument();
  });

  it('shows parse error count when > 0', () => {
    act(() => {
      orderStoreApi.getState().setConnectionStatus('connected');
      orderStoreApi.getState().incrementParseErrors();
      orderStoreApi.getState().incrementParseErrors();
    });
    render(<ConnectionStatus />);
    expect(screen.getByText(/2 parse errors/)).toBeInTheDocument();
  });
});
```

- [ ] **Step 2: Run all tests**

```bash
cd /Users/rajuroopani/Work6/experiments/orders-realtime
npx vitest run
```
Expected: All unit and integration tests PASS.

- [ ] **Step 3: Run with coverage**

```bash
npx vitest run --coverage
```
Expected: Coverage report generated. Core utils (`sortedList.ts`, `priceIndex.ts`) should be at 90%+.

- [ ] **Step 4: Commit**

```bash
git add tests/integration/
git commit -m "test: add integration tests for order flow and UI components"
```

---

### Task 13: Final smoke test + README

**Files:**
- Create: `README.md`

- [ ] **Step 1: Write `README.md`**

```markdown
# Orders Dashboard

Real-time order tracking dashboard for Cloud Kitchens. Streams orders via WebSocket
and allows price-range filtering at scale (10k+ orders).

## Quick Start

**Terminal 1 — Start the mock server:**
\`\`\`bash
cd server && npm install && npm run dev
\`\`\`

**Terminal 2 — Start the frontend:**
\`\`\`bash
npm install && npm run dev
\`\`\`

Open http://localhost:5173

## Architecture

- **Real-time:** WebSocket → Web Worker (parse/batch) → Zustand store → React
- **Data structures:** `Map<id, Order>` (O(1) CRUD) + `PriceIndex` sorted array (O(log n + k) range)
- **Concurrency:** Web Worker for off-thread parsing, React 18 `useTransition` + `useDeferredValue` for non-blocking UI
- **Scale:** `@tanstack/virtual` renders ~20 DOM nodes regardless of list size

## Testing

\`\`\`bash
npm test              # Run all tests
npm run test:coverage # With coverage report
\`\`\`

## Environment Variables

| Variable | Default | Description |
|---|---|---|
| `VITE_WS_URL` | `ws://localhost:3001/ws` | WebSocket server URL |
| `PORT` | `3001` | Server port |
| `NEW_ORDER_INTERVAL_MS` | `400` | How often new orders are generated |
```

- [ ] **Step 2: Final end-to-end smoke test**

With both server and client running:
1. Open http://localhost:5173
2. Verify: status pill shows "Connected" in green
3. Verify: orders stream in and total count increments
4. Verify: type `10` in Min Price — list filters to show only orders ≥ $10
5. Verify: type `50` in Max Price — result count decreases
6. Verify: clear filters — all orders return

- [ ] **Step 3: Final commit**

```bash
git add README.md
git commit -m "docs: add README with architecture and quick start"
```

---

## Complete File Checklist

- [ ] `package.json`
- [ ] `vite.config.ts`
- [ ] `tsconfig.json`
- [ ] `index.html`
- [ ] `tailwind.config.js`
- [ ] `postcss.config.js`
- [ ] `src/index.css`
- [ ] `src/main.tsx`
- [ ] `src/App.tsx`
- [ ] `src/types/order.ts`
- [ ] `src/utils/sortedList.ts`
- [ ] `src/utils/priceIndex.ts`
- [ ] `src/workers/orderProcessor.worker.ts`
- [ ] `src/services/websocketService.ts`
- [ ] `src/store/orderStore.ts`
- [ ] `src/hooks/useWebSocket.ts`
- [ ] `src/hooks/useOrderSearch.ts`
- [ ] `src/hooks/useThroughput.ts`
- [ ] `src/components/ConnectionStatus.tsx`
- [ ] `src/components/StatsPanel.tsx`
- [ ] `src/components/OrderFilters.tsx`
- [ ] `src/components/OrderCard.tsx`
- [ ] `src/components/OrderList.tsx`
- [ ] `server/src/types.ts`
- [ ] `server/src/orderGenerator.ts`
- [ ] `server/src/index.ts`
- [ ] `tests/setup.ts`
- [ ] `tests/unit/sortedList.test.ts`
- [ ] `tests/unit/priceIndex.test.ts`
- [ ] `tests/unit/orderProcessor.test.ts`
- [ ] `tests/unit/orderStore.test.ts`
- [ ] `tests/integration/orderFlow.test.tsx`
- [ ] `README.md`
