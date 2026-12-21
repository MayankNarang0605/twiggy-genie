export interface UserProfile {
  id: string;
  email: string;
  full_name: string;
  is_eval: boolean;
  city: string;
  address_text: string;
  diet: "veg" | "nonveg" | "jain" | "eggetarian";
  allergens: string[];
  default_budget: number;
  created_at: string;
}

export interface ToolCallTrace {
  tool: string;
  arguments?: Record<string, unknown>;
  ok?: boolean;
  code?: string | null;
  duration_ms?: number;
  summary?: string;
  status?: "running" | "done" | "error";
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant" | "tool";
  content: string;
  tool_calls_json?: ToolCallTrace[] | null;
  isClarification?: boolean;
  isError?: boolean;
  latency_ms?: number | null;
  created_at: string;
}

export interface ConversationSummary {
  id: string;
  title: string;
  context_json?: {
    pending_preview?: {
      preview?: OrderPreviewData;
    } | null;
    last_order_number?: string;
  };
  created_at: string;
  updated_at: string;
}

export interface CartItemData {
  item_id: string;
  dish_id: string;
  name: string;
  quantity: number;
  unit_price: string;
  line_total: string;
  veg_type?: string | null;
  jain_friendly?: boolean | null;
  spice_level?: number | null;
  allergens?: string[] | null;
}

export interface CartData {
  cart_id?: string;
  restaurant?: {
    restaurant_id: string;
    name: string;
    city: string;
    cuisine: string;
    is_open: boolean;
  } | null;
  items: CartItemData[];
  item_count: number;
  subtotal: string;
  delivery_fee: string;
  platform_fee?: string;
  taxes: string;
  total_amount: string;
  eta_minutes?: number | null;
  within_budget?: boolean;
  budget_warning?: string | null;
  requires_high_value_ack?: boolean;
  warnings?: string[];
}

export interface OrderPreviewData {
  confirmation_id: string;
  expires_at: string;
  restaurant: {
    restaurant_id: string;
    name: string;
    city: string;
    cuisine: string;
  };
  delivery_address: string;
  items: Array<{
    dish_id: string;
    name: string;
    quantity: number;
    unit_price: string;
    line_total: string;
  }>;
  subtotal: string;
  delivery_fee: string;
  taxes: string;
  total_amount: string;
  eta_minutes: number;
  within_budget?: boolean;
  budget_warning?: string | null;
  requires_high_value_ack?: boolean;
  high_value_threshold?: string;
}

export interface OrderStatusEntry {
  previous_status: string | null;
  status: string;
  note: string;
  changed_at: string | null;
}

export interface OrderData {
  order_id: string;
  order_number: string;
  status: string;
  restaurant: {
    restaurant_id: string;
    name?: string;
    city?: string;
    cuisine?: string;
  };
  delivery_address: string;
  subtotal: string;
  delivery_fee: string;
  taxes: string;
  total_amount: string;
  eta_minutes: number;
  items: Array<{
    dish_id: string;
    name: string;
    quantity: number;
    unit_price: string;
    line_total: string;
  }>;
  status_history: OrderStatusEntry[];
  placed_at: string | null;
}

export const ORDER_STAGES = [
  "PLACED",
  "ACCEPTED",
  "PREPARING",
  "OUT_FOR_DELIVERY",
  "DELIVERED",
] as const;

export const SUPPORTED_CITIES = [
  "Bengaluru",
  "Mumbai",
  "Delhi",
  "Hyderabad",
  "Pune",
  "Chennai",
] as const;

export const SUPPORTED_ALLERGENS = [
  "dairy",
  "egg",
  "gluten",
  "peanut",
  "shellfish",
  "soy",
  "tree_nut",
] as const;
