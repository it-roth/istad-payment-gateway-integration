"use client";

import {
  ArrowLeft,
  ArrowRight,
  BadgeCheck,
  Check,
  CircleHelp,
  CreditCard,
  LockKeyhole,
  Minus,
  PackageCheck,
  Plus,
  QrCode,
  ShieldCheck,
  ShoppingBag,
  ShoppingCart,
  Smartphone,
  Trash2,
} from "lucide-react";
import Image from "next/image";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  EmbeddedCheckout,
  EmbeddedCheckoutProvider,
} from "@stripe/react-stripe-js";
import {
  CheckoutElementsProvider,
  CheckoutForm,
  CheckoutFormProvider,
  PaymentElement as CheckoutPaymentElement,
  useCheckoutElements,
  useCheckoutForm,
} from "@stripe/react-stripe-js/checkout";
import { loadStripe, type StripeCheckoutFormConfirmEvent } from "@stripe/stripe-js";
import { FormEvent, useCallback, useEffect, useMemo, useRef, useState } from "react";

type Product = {
  id: string;
  businessId: string;
  name: string;
  description: string;
  price: number;
  currency: string;
};
const stripePromises = new Map<string, ReturnType<typeof loadStripe>>();

function getStripePromise(publishableKey?: string) {
  if (!publishableKey) return null;
  let promise = stripePromises.get(publishableKey);
  if (!promise) {
    promise = loadStripe(publishableKey);
    stripePromises.set(publishableKey, promise);
  }
  return promise;
}

type Customer = {
  username?: string;
  givenName?: string;
  familyName?: string;
};

type OrderLine = {
  productId: string;
  name: string;
  quantity: number;
  price: number;
  subTotal: number;
};

type Order = {
  id: string;
  status: string;
  total: number;
  currency: string;
  items: OrderLine[];
};

type Payment = {
  id: string;
  order_id: string;
  amount: number;
  currency: string;
  method: "BAKONG" | "STRIPE";
  status: "PENDING" | "PAID" | "FAILED" | "EXPIRED";
  expires_at: string;
  receiver_name?: string | null;
  stripe_ui_mode?: "hosted_page" | "embedded_page" | "form" | "elements";
  checkout_url?: string;
  client_secret?: string;
  publishable_key?: string;
};

type BakongDeeplinkResponse = {
  data?: { shortLink?: string };
};

type ApiError = { detail?: string | { msg?: string }[] | Record<string, unknown> };
type CheckoutStep = "shop" | "checkout" | "payment" | "complete";
type PaymentMethod = "BAKONG" | "STRIPE";
type StripeMode = NonNullable<Payment["stripe_ui_mode"]>;

class ApiRequestError extends Error {
  constructor(message: string, readonly statusCode: number) {
    super(message);
    this.name = "ApiRequestError";
  }
}

type StorefrontHistoryState = {
  storefrontStep?: CheckoutStep;
  orderId?: string;
  paymentId?: string;
};

function writeStorefrontHistoryStep(
  step: CheckoutStep,
  orderId?: string,
  paymentId?: string,
  replace = false,
) {
  const currentState = window.history.state && typeof window.history.state === "object"
    ? window.history.state as Record<string, unknown>
    : {};
  const nextState = { ...currentState, storefrontStep: step, orderId, paymentId };
  if (replace) {
    window.history.replaceState(nextState, "", window.location.pathname);
  } else {
    window.history.pushState(nextState, "", window.location.pathname);
  }
}

async function requestJson<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, {
    ...init,
    credentials: "same-origin",
    headers: {
      ...(init?.body ? { "Content-Type": "application/json" } : {}),
      ...init?.headers,
    },
  });
  const contentType = response.headers.get("content-type") ?? "";
  const body: unknown = contentType.includes("application/json")
    ? await response.json()
    : null;

  if (!response.ok) {
    const detail = (body as ApiError | null)?.detail;
    let message: string;
    if (typeof detail === "string") {
      message = detail;
    } else if (Array.isArray(detail)) {
      message = detail.map((item) => item.msg).filter(Boolean).join(", ");
    } else if (detail && typeof detail === "object") {
      const code = detail.errorCode ?? detail.responseCode;
      const description = [
        detail.responseMessage,
        detail.errorMessage,
        detail.message,
        detail.error,
        detail.detail,
      ].find((value): value is string => typeof value === "string");
      message = [
        code !== undefined ? `Provider error ${String(code)}` : "",
        description ?? "",
      ].filter(Boolean).join(": ");
    } else {
      message = "";
    }
    if (!message) {
      message = response.status === 503
        ? "Payment service unavailable (HTTP 503). Check the FastAPI logs for Bakong's response or a local configuration issue."
        : `Request failed (${response.status}).`;
    }
    throw new ApiRequestError(message, response.status);
  }
  if (body === null) throw new Error("The service returned an unexpected response.");
  return body as T;
}

function formatMoney(value: number, currency: string) {
  return new Intl.NumberFormat("en-US", {
    style: "currency",
    currency,
    maximumFractionDigits: currency === "KHR" ? 0 : 2,
  }).format(value);
}

function formatAmount(value: number, currency: string) {
  const fractionDigits = currency === "KHR" ? 0 : 2;
  return new Intl.NumberFormat("en-US", {
    minimumFractionDigits: fractionDigits,
    maximumFractionDigits: fractionDigits,
  }).format(value);
}

function shortId(value: string) {
  return value.slice(0, 8).toUpperCase();
}

function StripeCheckoutForm({
  onSubmitted,
}: {
  onSubmitted: () => void;
}) {
  const checkoutState = useCheckoutForm();
  const [error, setError] = useState("");

  if (checkoutState.type === "error") {
    return <p className="inline-error" role="alert">{checkoutState.error.message}</p>;
  }

  if (checkoutState.type !== "success") {
    return <div className="waiting-status"><span className="spinner" />Loading secure Stripe form…</div>;
  }
  const checkout = checkoutState.checkout;

  async function confirm(event: StripeCheckoutFormConfirmEvent) {
    setError("");
    try {
      const result = await checkout.confirm({
        redirect: "if_required",
        formConfirmEvent: event,
      });
      if (result.type === "error") {
        setError(result.error.message);
        return;
      }
      onSubmitted();
    } catch (submitError) {
      setError(submitError instanceof Error ? submitError.message : "The payment could not be completed.");
    }
  }

  return (
    <div className="stripe-form">
      <CheckoutForm
        onConfirm={confirm}
        options={{ layout: "expanded" }}
      />
      {error && <p className="inline-error" role="alert">{error}</p>}
      <p className="secure-note"><ShieldCheck size={14} /> Encrypted and processed securely by Stripe</p>
    </div>
  );
}

function StripeCheckoutElements({
  onSubmitted,
}: {
  onSubmitted: () => void;
}) {
  const checkoutState = useCheckoutElements();
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");

  if (checkoutState.type === "error") {
    return <p className="inline-error" role="alert">{checkoutState.error.message}</p>;
  }

  if (checkoutState.type !== "success") {
    return <div className="waiting-status"><span className="spinner" />Loading secure Stripe payment methods…</div>;
  }
  const checkout = checkoutState.checkout;

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSubmitting(true);
    setError("");
    try {
      const result = await checkout.confirm({
        redirect: "if_required",
      });
      if (result.type === "error") {
        setError(result.error.message);
      } else {
        onSubmitted();
      }
    } catch (submitError) {
      setError(submitError instanceof Error ? submitError.message : "The payment could not be completed.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <form className="stripe-form" onSubmit={submit}>
      <CheckoutPaymentElement options={{ layout: "tabs" }} />
      {error && <p className="inline-error" role="alert">{error}</p>}
      <Button type="submit" className="button button-primary pay-button" disabled={submitting}>
        <LockKeyhole size={16} />
        {submitting ? "Processing securely…" : "Pay securely"}
      </Button>
      <p className="secure-note"><ShieldCheck size={14} /> Encrypted and processed securely by Stripe</p>
    </form>
  );
}

export default function PaymentStorefront() {
  const [products, setProducts] = useState<Product[]>([]);
  const [cart, setCart] = useState<Record<string, number>>({});
  const [customer, setCustomer] = useState<Customer | null>(null);
  const [profileNote, setProfileNote] = useState("");
  const [step, setStep] = useState<CheckoutStep>("shop");
  const [order, setOrder] = useState<Order | null>(null);
  const [payment, setPayment] = useState<Payment | null>(null);
  const [paymentMethod, setPaymentMethod] = useState<PaymentMethod>("STRIPE");
  const [stripeMode, setStripeMode] = useState<StripeMode>("elements");
  const [street, setStreet] = useState("");
  const [city, setCity] = useState("");
  const [postalCode, setPostalCode] = useState("");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [openingBakongApp, setOpeningBakongApp] = useState(false);
  const [error, setError] = useState("");
  const [paymentStatusIssue, setPaymentStatusIssue] = useState("");
  const [notice, setNotice] = useState("");
  const [awaitingProviderConfirmation, setAwaitingProviderConfirmation] = useState(false);
  const [secondsLeft, setSecondsLeft] = useState(0);
  const handledReturn = useRef<string | null>(null);

  const cartProducts = useMemo(
    () => products
      .filter((product) => (cart[product.id] ?? 0) > 0)
      .map((product) => ({ product, quantity: cart[product.id] })),
    [cart, products],
  );
  const cartCount = cartProducts.reduce((total, item) => total + item.quantity, 0);
  const estimatedTotal = cartProducts.reduce(
    (total, item) => total + Number(item.product.price) * item.quantity,
    0,
  );
  const cartBusinessId = cartProducts[0]?.product.businessId;
  const customerName = [customer?.givenName, customer?.familyName].filter(Boolean).join(" ");
  const checkoutPayment = order && payment?.order_id === order.id ? payment : null;

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const currentState = window.history.state as StorefrontHistoryState | null;
    if (params.has("payment_id") || currentState?.storefrontStep) return;
    writeStorefrontHistoryStep("shop", undefined, undefined, true);
  }, []);

  useEffect(() => {
    function handlePopState(event: PopStateEvent) {
      const historyState = event.state as StorefrontHistoryState | null;
      if (historyState?.storefrontStep === "shop") {
        setStep("shop");
      } else if (
        historyState?.storefrontStep === "checkout"
        && order?.id === historyState.orderId
      ) {
        setStep("checkout");
      } else if (
        historyState?.storefrontStep === "payment"
        && payment?.id === historyState.paymentId
      ) {
        setStep("payment");
      } else if (
        historyState?.storefrontStep === "complete"
        && payment?.status === "PAID"
        && payment.id === historyState.paymentId
      ) {
        setStep("complete");
      } else {
        setStep("shop");
      }
    }

    window.addEventListener("popstate", handlePopState);
    return () => window.removeEventListener("popstate", handlePopState);
  }, [order?.id, payment?.id, payment?.status]);

  useEffect(() => {
    let active = true;
    async function loadStore() {
      setLoading(true);
      const [catalogResult, customerResult] = await Promise.allSettled([
        requestJson<Product[]>("/api/products"),
        requestJson<Customer>("/api/customers/me"),
      ]);
      if (!active) return;
      if (catalogResult.status === "fulfilled") {
        setProducts(catalogResult.value);
      } else {
        setError(catalogResult.reason instanceof Error
          ? catalogResult.reason.message
          : "Could not load products. Check the Spring Business Service.");
      }
      if (customerResult.status === "fulfilled") {
        setCustomer(customerResult.value);
      } else if (customerResult.reason instanceof Error && customerResult.reason.message.includes("404")) {
        setProfileNote("Your customer profile will be created securely when you place an order.");
      } else {
        setProfileNote("Your IAM sign-in will be used to load or create your customer profile.");
      }
      setLoading(false);
    }
    void loadStore();
    return () => { active = false; };
  }, []);

  const refreshPayment = useCallback(async (
    paymentId: string,
    backgroundBakongCheck = false,
  ): Promise<Payment["status"] | null> => {
    try {
      const updatedPayment = await requestJson<Payment>(`/api/payments/${encodeURIComponent(paymentId)}`);
      const paidOrder = updatedPayment.status === "PAID"
        ? await requestJson<Order>(`/api/orders/${encodeURIComponent(updatedPayment.order_id)}`)
        : null;
      if (paidOrder && paidOrder.status !== "PAID") {
        throw new Error("Waiting for the Order Service to confirm payment.");
      }
      setPaymentStatusIssue("");
      setPayment((currentPayment) => {
        if (
          updatedPayment.status !== "PENDING"
          || currentPayment?.id !== updatedPayment.id
        ) {
          return updatedPayment;
        }

        return {
          ...updatedPayment,
          stripe_ui_mode: currentPayment.stripe_ui_mode ?? updatedPayment.stripe_ui_mode,
          checkout_url: currentPayment.checkout_url ?? updatedPayment.checkout_url,
          client_secret: currentPayment.client_secret ?? updatedPayment.client_secret,
          publishable_key: currentPayment.publishable_key ?? updatedPayment.publishable_key,
        };
      });
      if (paidOrder) {
        setAwaitingProviderConfirmation(false);
        setOrder(paidOrder);
        const historyState = window.history.state as StorefrontHistoryState | null;
        if (historyState?.storefrontStep !== "complete") {
          writeStorefrontHistoryStep("complete", paidOrder.id, updatedPayment.id);
        }
        setStep("complete");
        setNotice("Payment verified. Your order is confirmed.");
      } else if (["FAILED", "EXPIRED"].includes(updatedPayment.status)) {
        setAwaitingProviderConfirmation(false);
        setNotice("This payment did not complete. You can try another payment method.");
      }
      return updatedPayment.status;
    } catch (refreshError) {
      if (
        backgroundBakongCheck
        && refreshError instanceof ApiRequestError
        && refreshError.statusCode === 503
      ) {
        setPaymentStatusIssue(
          "Payment confirmation is temporarily unavailable. Check your banking app before trying again.",
        );
      } else {
        setError(refreshError instanceof Error ? refreshError.message : "Could not refresh payment status.");
      }
      return null;
    }
  }, []);

  const paymentId = payment?.id;
  const paymentStatus = payment?.status;
  const paymentMethodValue = payment?.method;
  const paymentExpiresAt = payment?.expires_at;

  useEffect(() => {
    const paymentFlowIsVisible = step === "payment"
      || (step === "checkout" && awaitingProviderConfirmation);
    if (!paymentFlowIsVisible || !paymentId || paymentStatus !== "PENDING") return;
    if (paymentMethodValue === "STRIPE" && !awaitingProviderConfirmation) return;
    if (paymentMethodValue === "BAKONG" && step !== "payment") return;

    let active = true;
    let timer: number;
    let attempt = 1;
    const delays = paymentMethodValue === "BAKONG"
      ? [60_000]
      : [1_000, 2_000, 4_000, 8_000, 15_000, 30_000];

    const poll = async () => {
      const status = await refreshPayment(paymentId, paymentMethodValue === "BAKONG");
      if (!active || (status !== "PENDING" && status !== null)) return;
      const delay = delays[Math.min(attempt, delays.length - 1)];
      attempt += 1;
      timer = window.setTimeout(() => void poll(), delay);
    };

    timer = window.setTimeout(() => void poll(), delays[0]);
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [
    awaitingProviderConfirmation,
    paymentId,
    paymentMethodValue,
    paymentStatus,
    refreshPayment,
    step,
  ]);

  useEffect(() => {
    if (step !== "payment" || paymentMethodValue !== "BAKONG" || paymentStatus !== "PENDING" || !paymentId || !paymentExpiresAt) return;
    const updateCountdown = () => {
      const remaining = Math.max(0, Math.ceil(
        (new Date(paymentExpiresAt).getTime() - Date.now()) / 1000,
      ));
      setSecondsLeft(remaining);
    };
    updateCountdown();
    const timer = window.setInterval(updateCountdown, 1000);
    return () => window.clearInterval(timer);
  }, [paymentExpiresAt, paymentId, paymentMethodValue, paymentStatus, refreshPayment, step]);

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const paymentId = params.get("payment_id");
    if (!paymentId || handledReturn.current === paymentId) return;
    handledReturn.current = paymentId;
    writeStorefrontHistoryStep("payment", undefined, paymentId, true);
    setStep("payment");
    setAwaitingProviderConfirmation(params.get("result") === "success");
    setNotice("");

    void (async () => {
      try {
        const returnedPayment = await requestJson<Payment>(
          `/api/payments/${encodeURIComponent(paymentId)}`,
        );
        setPayment(returnedPayment);
        const returnedOrder = await requestJson<Order>(
          `/api/orders/${encodeURIComponent(returnedPayment.order_id)}`,
        );
        setOrder(returnedOrder);
        writeStorefrontHistoryStep("payment", returnedOrder.id, paymentId, true);
        if (params.get("result") === "cancelled") {
          await requestJson<Payment>(`/api/payments/${encodeURIComponent(paymentId)}/cancel`, {
            method: "POST",
          });
        }
        await refreshPayment(paymentId, returnedPayment.method === "BAKONG");
      } catch (returnError) {
        setError(returnError instanceof Error ? returnError.message : "Could not verify the returned payment.");
      }
    })();
  }, [refreshPayment]);

  function changeQuantity(productId: string, delta: number) {
    setCart((current) => {
      const next = { ...current };
      const quantity = (next[productId] ?? 0) + delta;
      if (quantity <= 0) delete next[productId];
      else next[productId] = Math.min(quantity, 10);
      return next;
    });
    setError("");
  }

  async function placeOrder(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!cartProducts.length) {
      setError("Add at least one product to your cart first.");
      return;
    }
    setBusy(true);
    setError("");
    try {
      const createdOrder = await requestJson<Order>("/api/orders", {
        method: "POST",
        body: JSON.stringify({
          items: cartProducts.map(({ product, quantity }) => ({
            productId: product.id,
            quantity,
          })),
          address: { street: street.trim(), city: city.trim(), postalCode: postalCode.trim() },
        }),
      });
      setPayment(null);
      setOrder(createdOrder);
      writeStorefrontHistoryStep("checkout", createdOrder.id);
      setStep("checkout");
      setNotice("");
    } catch (orderError) {
      setError(orderError instanceof Error ? orderError.message : "Could not create the order.");
    } finally {
      setBusy(false);
    }
  }

  async function beginPayment(method: PaymentMethod = paymentMethod) {
    if (
      !order
      || (payment?.order_id === order.id && ["PENDING", "PAID"].includes(payment.status))
    ) return;
    setBusy(true);
    setAwaitingProviderConfirmation(false);
    setPaymentStatusIssue("");
    setError("");
    setNotice("");
    try {
      const createdPayment = await requestJson<Payment>("/api/payments", {
        method: "POST",
        body: JSON.stringify({
          order_id: order.id,
          method,
          ...(method === "STRIPE" ? { stripe_ui_mode: stripeMode } : {}),
        }),
      });
      setPayment(createdPayment);
      writeStorefrontHistoryStep("payment", order.id, createdPayment.id);
      setStep("payment");
      if (method === "STRIPE" && createdPayment.stripe_ui_mode === "hosted_page") {
        if (!createdPayment.checkout_url) throw new Error("Stripe did not return a hosted checkout URL.");
        window.location.assign(createdPayment.checkout_url);
      }
    } catch (paymentError) {
      setError(paymentError instanceof Error ? paymentError.message : "Could not start the payment.");
    } finally {
      setBusy(false);
    }
  }

  function retryPayment() {
    if (!order) return;
    setPayment(null);
    setAwaitingProviderConfirmation(false);
    setError("");
    setNotice("");
    writeStorefrontHistoryStep("checkout", order.id, undefined, true);
    setStep("checkout");
  }

  async function cancelPendingStripePayment() {
    if (!payment || payment.method !== "STRIPE" || payment.status !== "PENDING") return;
    setBusy(true);
    setError("");
    try {
      const cancelledPayment = await requestJson<Payment>(
        `/api/payments/${encodeURIComponent(payment.id)}/cancel`,
        { method: "POST" },
      );
      setPayment(cancelledPayment);
      if (cancelledPayment.status === "PAID") {
        await refreshPayment(cancelledPayment.id);
      } else {
        setNotice("Payment cancelled. You can try another payment method.");
      }
    } catch (cancelError) {
      setError(cancelError instanceof Error ? cancelError.message : "Could not cancel this payment.");
    } finally {
      setBusy(false);
    }
  }

  function resumePendingPayment() {
    if (!order || !checkoutPayment || checkoutPayment.status !== "PENDING") return;
    writeStorefrontHistoryStep("payment", order.id, checkoutPayment.id);
    setStep("payment");
  }

  function showPaidOrder() {
    if (!order || !checkoutPayment || checkoutPayment.status !== "PAID") return;
    writeStorefrontHistoryStep("complete", order.id, checkoutPayment.id);
    setStep("complete");
  }

  async function payViaBakongApp() {
    if (!payment || payment.method !== "BAKONG" || payment.status !== "PENDING") return;
    setOpeningBakongApp(true);
    setError("");
    try {
      const response = await requestJson<BakongDeeplinkResponse>(
        `/api/payments/${encodeURIComponent(payment.id)}/deeplink`,
        { method: "POST" },
      );
      if (!response.data?.shortLink) {
        throw new Error("Bakong did not return a payment link.");
      }
      const shortLink = new URL(response.data.shortLink);
      if (shortLink.protocol !== "https:") {
        throw new Error("Bakong returned an invalid payment link.");
      }
      window.location.assign(shortLink.href);
    } catch (deeplinkError) {
      setError(deeplinkError instanceof Error
        ? deeplinkError.message
        : "Could not open the Bakong app.");
    } finally {
      setOpeningBakongApp(false);
    }
  }

  const canRetry = Boolean(payment && ["FAILED", "EXPIRED"].includes(payment.status));
  const stripePromise = getStripePromise(payment?.publishable_key);

  return (
    <main className="storefront">
      <header className="site-header">
        <a className="brand" href="/pay" aria-label="ISTAD Market home">
          <span className="brand-mark"><Image src="/istad-seal.png" alt="" width={39} height={39} priority /></span>
          <span className="brand-copy"><strong>ISTAD</strong><small>MARKET</small></span>
        </a>
        <div className="header-actions">
          <Badge variant="secondary" className="account-chip"><span className="account-dot" />{customerName || customer?.username || "Signed in"}</Badge>
          <a className="cart-button" href="#your-cart" aria-label={`Cart with ${cartCount} items`}>
            <ShoppingCart size={18} /><span>Cart</span><b>{cartCount}</b>
          </a>
        </div>
      </header>

      <div className="main-content">
        <div className="section-heading" id="products">
          <div>
            <span className="eyebrow muted">
              {step === "shop" ? "THE COLLECTION" : step === "complete" ? "ORDER COMPLETE" : "ISTAD MARKET · SECURE CHECKOUT"}
            </span>
            <h2>
              {step === "shop"
                ? "Find your next favorite."
                : step === "checkout"
                  ? "Your order, your way."
                  : step === "payment"
                    ? "Complete your payment."
                    : "Thank you for your order."}
            </h2>
          </div>
          {step === "shop" ? (
            <span className="item-count">{products.length} items <span>·</span> carefully selected</span>
          ) : step !== "complete" ? (
            <ol className="checkout-progress" aria-label="Checkout progress">
              <li className="checkout-progress-done"><span><Check size={13} /></span><small>Order</small></li>
              <li className="checkout-progress-line" aria-hidden="true" />
              <li className={step === "checkout" ? "checkout-progress-current" : "checkout-progress-done"} aria-current={step === "checkout" ? "step" : undefined}>
                <span>{step === "checkout" ? "2" : <Check size={13} />}</span><small>Payment</small>
              </li>
            </ol>
          ) : null}
        </div>

        {profileNote && <div className="profile-note"><BadgeCheck size={17} />{profileNote}</div>}
        {error && <div className="alert alert-error" role="alert">{error}</div>}
        {notice && <div className="alert alert-success" role="status">{notice}</div>}

        {step === "shop" && (
          <div className="shop-layout">
            <section className="product-area" aria-label="Products">
              {loading ? (
                <div className="loading-grid">{[1, 2, 3].map((item) => <div className="skeleton-card" key={item} />)}</div>
              ) : products.length ? (
                <div className="product-grid">
                  {products.map((product, index) => {
                    const quantity = cart[product.id] ?? 0;
                    const inOtherBusiness = Boolean(cartBusinessId && cartBusinessId !== product.businessId);
                    return (
                      <Card className="product-card" key={product.id}>
                        <div className={`product-visual visual-${index % 3}`}>
                          <Badge variant="secondary" className="product-tag">{index === 0 ? "BESTSELLER" : index === 1 ? "JUST IN" : "EDITOR'S PICK"}</Badge>
                          <div className="product-orbit"><Smartphone size={58} strokeWidth={1.1} /></div>
                          <span className="product-number">0{index + 1}</span>
                        </div>
                        <div className="product-info">
                          <div>
                            <span className="product-category">TECHNOLOGY</span>
                            <h3>{product.name}</h3>
                            <p className="product-description">{product.description}</p>
                          </div>
                          <div className="product-buy-row">
                            <strong>{formatMoney(Number(product.price), product.currency)}</strong>
                            {quantity ? (
                              <div className="quantity-control" aria-label={`Quantity ${quantity}`}>
                                <Button variant="ghost" size="icon" onClick={() => changeQuantity(product.id, -1)} aria-label="Remove one"><Minus size={14} /></Button>
                                <span>{quantity}</span>
                                <Button variant="ghost" size="icon" onClick={() => changeQuantity(product.id, 1)} aria-label="Add one"><Plus size={14} /></Button>
                              </div>
                            ) : (
                              <Button
                                variant="outline"
                                size="sm"
                                className="add-button"
                                disabled={inOtherBusiness}
                                onClick={() => changeQuantity(product.id, 1)}
                                title={inOtherBusiness ? "Orders can contain products from one business at a time." : undefined}
                              >
                                Add to bag <Plus size={15} />
                              </Button>
                            )}
                          </div>
                          {inOtherBusiness && <p className="small-hint">Checkout one store at a time</p>}
                        </div>
                      </Card>
                    );
                  })}
                </div>
              ) : (
                <div className="empty-state"><PackageCheck size={25} /><h3>Products are unavailable</h3><p>Check that the Business Service is running and try refreshing this page.</p></div>
              )}
            </section>

            <Card className="cart-panel" id="your-cart">
              <div className="panel-title"><div><span className="eyebrow muted">YOUR SELECTION</span><h2>Your bag <span>{cartCount}</span></h2></div><ShoppingBag size={20} /></div>
              {cartProducts.length ? (
                <>
                  <div className="cart-lines">
                    {cartProducts.map(({ product, quantity }) => (
                      <div className="cart-line" key={product.id}>
                        <div className="cart-thumb"><Smartphone size={22} /></div>
                        <div className="cart-line-copy"><strong>{product.name}</strong><span>{formatMoney(Number(product.price), product.currency)}</span></div>
                        <div className="cart-line-actions">
                          <span>×{quantity}</span>
                          <Button variant="ghost" size="icon" aria-label={`Remove ${product.name}`} onClick={() => setCart((current) => {
                            const next = { ...current }; delete next[product.id]; return next;
                          })}><Trash2 size={14} /></Button>
                        </div>
                      </div>
                    ))}
                  </div>
                  <div className="cart-total"><span>Estimated subtotal</span><strong>{formatMoney(estimatedTotal, cartProducts[0].product.currency)}</strong></div>
                  <p className="estimate-note">Final prices and total are confirmed by the Order Service.</p>
                  <form className="address-form" onSubmit={placeOrder}>
                    <Label htmlFor="street">Delivery address</Label>
                    <Input id="street" autoComplete="street-address" placeholder="Street address" maxLength={255} required value={street} onChange={(event) => setStreet(event.target.value)} />
                    <div className="address-row">
                      <Input aria-label="City" autoComplete="address-level2" placeholder="City" maxLength={255} required value={city} onChange={(event) => setCity(event.target.value)} />
                      <Input aria-label="Postal code" autoComplete="postal-code" placeholder="Postal code" maxLength={32} value={postalCode} onChange={(event) => setPostalCode(event.target.value)} />
                    </div>
                    <Button className="button button-dark full-width" disabled={busy || loading}>
                      {busy ? "Creating your order…" : <>Continue to checkout <ArrowRight size={16} /></>}
                    </Button>
                    <p className="secure-note"><LockKeyhole size={13} /> Secure checkout powered by ISTAD</p>
                  </form>
                </>
              ) : (
                <div className="empty-cart"><ShoppingCart size={25} /><p>Your bag is taking a little break.</p><span>Add something you love to get started.</span></div>
              )}
            </Card>
          </div>
        )}

        {step === "checkout" && order && (
          <section className="checkout-layout">
            <div className="checkout-main">
              <Button variant="ghost" className="back-link" onClick={() => window.history.back()}><ArrowLeft size={15} /> Back to collection</Button>
              <div className="checkout-title"><span className="eyebrow muted">PAYMENT METHOD</span><h2>Choose how to pay.</h2><p>Select a secure way to complete your order.</p></div>
              {checkoutPayment?.status === "PENDING" && (
                <div className="pending-payment-panel" role="status">
                  <div>
                    <strong>A payment is already in progress</strong>
                    <p>Resume it, or cancel it before starting a different payment.</p>
                  </div>
                  <div className="pending-payment-actions">
                    <Button variant="outline" onClick={resumePendingPayment}>Resume payment</Button>
                    {checkoutPayment.method === "STRIPE" && (
                      <Button variant="outline" disabled={busy} onClick={() => void cancelPendingStripePayment()}>
                        {busy ? "Cancelling…" : "Cancel payment"}
                      </Button>
                    )}
                  </div>
                </div>
              )}
              {checkoutPayment?.status === "PAID" && (
                <div className="pending-payment-panel" role="status">
                  <div>
                    <strong>This order has already been paid</strong>
                    <p>Review the confirmed order instead of starting another payment.</p>
                  </div>
                  <Button variant="outline" onClick={showPaidOrder}>View confirmation</Button>
                </div>
              )}
              <div className="payment-method-switch" role="radiogroup" aria-label="Choose a payment method">
                <Button variant="outline" role="radio" aria-checked={paymentMethod === "STRIPE"} className={`payment-choice ${paymentMethod === "STRIPE" ? "selected" : ""}`} onClick={() => setPaymentMethod("STRIPE")} type="button">
                  <span className="choice-icon stripe-icon"><CreditCard size={21} strokeWidth={1.8} /></span>
                  <span className="choice-copy"><strong>Card and digital payments</strong><small>Secure checkout with Stripe</small></span>
                  {paymentMethod === "STRIPE" && <Check size={17} className="method-selected-check" />}
                </Button>
                <Button variant="outline" role="radio" aria-checked={paymentMethod === "BAKONG"} className={`payment-choice ${paymentMethod === "BAKONG" ? "selected" : ""}`} onClick={() => setPaymentMethod("BAKONG")} type="button">
                  <span className="choice-icon bakong-icon"><QrCode size={21} strokeWidth={1.8} /></span>
                  <span className="choice-copy"><strong>Bakong KHQR</strong><small>Scan with ABA or another supported bank app</small></span>
                  {paymentMethod === "BAKONG" && <Check size={17} className="method-selected-check" />}
                </Button>
              </div>
              {paymentMethod === "STRIPE" && (
                <div className="stripe-options">
                  <span className="stripe-options-label" id="stripe-mode-label">Checkout experience</span>
                  <div className="stripe-mode-grid" role="group" aria-labelledby="stripe-mode-label">
                    {([
                      ["elements", "Payment Element"],
                      ["form", "Card form"],
                      ["embedded_page", "Embedded"],
                      ["hosted_page", "Hosted"],
                    ] as const).map(([mode, title]) => (
                      <Button
                        key={mode}
                        type="button"
                        variant="outline"
                        aria-pressed={stripeMode === mode}
                        className={`stripe-mode-option ${stripeMode === mode ? "selected" : ""}`}
                        onClick={() => setStripeMode(mode)}
                      >
                        <span className="stripe-mode-radio">{stripeMode === mode && <span />}</span>
                        <span className="stripe-mode-copy"><strong>{title}</strong></span>
                      </Button>
                    ))}
                  </div>
                  {stripeMode === "elements" && <p>Available payment methods depend on your region and Stripe settings.</p>}
                </div>
              )}
              <div className="checkout-security"><ShieldCheck size={17} /><span><strong>Safe, secure checkout</strong><small>Your card details never touch our servers.</small></span><CircleHelp size={17} /></div>
              <Button className="button button-primary full-width continue-pay" onClick={() => void beginPayment()} disabled={busy || checkoutPayment?.status === "PENDING" || checkoutPayment?.status === "PAID"}>
                {busy ? "Preparing secure payment…" : <>Continue to payment <ArrowRight size={16} /></>}
              </Button>
              <p className="terms-note">By continuing, you agree to complete your payment through the selected provider.</p>
            </div>
            <OrderSummary order={order} />
          </section>
        )}

        {step === "payment" && payment && (
          <section className="payment-layout">
            <div className="payment-main">
              {payment.status !== "PENDING" && (
                <Button variant="ghost" className="back-link" onClick={() => window.history.back()}><ArrowLeft size={15} /> Back to payment options</Button>
              )}
              <div className="checkout-title"><span className="eyebrow muted">SECURE PAYMENT</span><h2>{payment.method === "BAKONG" ? "Scan to pay." : "Complete your payment."}</h2><p>Order <strong>#{shortId(payment.order_id)}</strong> · {formatMoney(Number(payment.amount), payment.currency)}</p></div>
              {payment.status === "PENDING" && payment.method === "BAKONG" && (
                <>
                  <div className="qr-card">
                    <div className="khqr-card-header">KHQR</div>
                    <div className="khqr-card-content">
                      <strong className="khqr-recipient">{payment.receiver_name || "Bakong merchant"}</strong>
                      <div className="khqr-total">
                        <strong className="qr-amount">{formatAmount(Number(payment.amount), payment.currency)}</strong>
                        <span className="khqr-currency">{payment.currency}</span>
                      </div>
                      <div className="khqr-divider" />
                      {secondsLeft > 0 && <div className="qr-frame"><Image unoptimized width={300} height={300} src={`/api/payments/${encodeURIComponent(payment.id)}/qr`} alt="Scan this KHQR code with a supported banking app" /></div>}
                    </div>
                  </div>
                  <div className="khqr-payment-meta">
                    <span className={`countdown ${secondsLeft < 60 ? "countdown-warning" : ""}`}>
                      <span>{Math.floor(secondsLeft / 60)}:{String(secondsLeft % 60).padStart(2, "0")}</span>
                      <span aria-hidden="true">|</span>
                      <span>{secondsLeft > 0 ? "QR will expire" : "Checking final payment status"}</span>
                    </span>
                    <div className="khqr-or"><span />Or<span /></div>
                    <Button
                      type="button"
                      className="bakong-app-button"
                      disabled={openingBakongApp || secondsLeft === 0}
                      onClick={() => void payViaBakongApp()}
                    >
                      <span className="bakong-app-icon"><Smartphone size={19} /></span>
                      <span className="bakong-app-copy">
                        <strong>{openingBakongApp ? "Opening Bakong App…" : "Pay via Bakong App"}</strong>
                        <small>Tap to pay with Bakong</small>
                      </span>
                      <ArrowRight size={17} />
                    </Button>
                  </div>
                </>
              )}
              {payment.status === "PENDING" && payment.method === "STRIPE" && payment.stripe_ui_mode === "embedded_page" && payment.client_secret && stripePromise && (
                <div className="embedded-checkout">
                  <EmbeddedCheckoutProvider
                    stripe={stripePromise}
                    options={{
                      clientSecret: payment.client_secret,
                      onComplete: () => {
                        setAwaitingProviderConfirmation(true);
                        void refreshPayment(payment.id);
                      },
                    }}
                  >
                    <EmbeddedCheckout />
                  </EmbeddedCheckoutProvider>
                </div>
              )}
              {payment.status === "PENDING" && payment.method === "STRIPE" && ["form", "elements"].includes(payment.stripe_ui_mode ?? "") && payment.client_secret && stripePromise && (
                <div className="stripe-card">
                  <div className="stripe-card-head"><span className="choice-icon stripe-icon"><CreditCard size={19} /></span><span><strong>{payment.stripe_ui_mode === "form" ? "Card details" : "Choose a payment method"}</strong><small>Powered by Stripe</small></span></div>
                  {payment.stripe_ui_mode === "form" ? (
                    <CheckoutFormProvider
                      stripe={stripePromise}
                      options={{
                        clientSecret: payment.client_secret,
                        appearance: { theme: "flat", variables: { colorPrimaryText: "#2563eb" } },
                      }}
                    >
                      <StripeCheckoutForm onSubmitted={() => {
                        setAwaitingProviderConfirmation(true);
                        void refreshPayment(payment.id);
                      }} />
                    </CheckoutFormProvider>
                  ) : (
                    <CheckoutElementsProvider
                      stripe={stripePromise}
                      options={{
                        clientSecret: payment.client_secret,
                        elementsOptions: {
                          appearance: { theme: "stripe", variables: { colorPrimary: "#2563eb", borderRadius: "8px" } },
                        },
                      }}
                    >
                      <StripeCheckoutElements onSubmitted={() => {
                        setAwaitingProviderConfirmation(true);
                        void refreshPayment(payment.id);
                      }} />
                    </CheckoutElementsProvider>
                  )}
                </div>
              )}
              {payment.status === "PENDING" && payment.method === "STRIPE" && payment.stripe_ui_mode === "hosted_page" && (
                <div className="waiting-card"><CreditCard size={24} /><strong>Opening Stripe Checkout…</strong><span>If you were not redirected, you can reopen the secure payment page.</span>                {payment.checkout_url && <Button asChild><a className="button button-primary" href={payment.checkout_url}>Open Stripe Checkout <ArrowRight size={15} /></a></Button>}</div>
              )}
              {payment.status === "PENDING" && (payment.method === "BAKONG" || awaitingProviderConfirmation) && (
                <div className="payment-confirmation" role="status" aria-live="polite">
                  <span className="spinner" />
                  <span className="payment-confirmation-copy">
                    <strong>{payment.method === "BAKONG" ? "Waiting for your bank payment" : "Confirming your payment"}</strong>
                    <small>
                      {payment.method === "BAKONG"
                        ? paymentStatusIssue || "This page will update after the payment is verified."
                        : "Payment submitted. Waiting for Stripe's secure confirmation."}
                    </small>
                  </span>
                </div>
              )}
              {payment.status === "PENDING" && payment.method === "STRIPE" && (
                <Button variant="outline" disabled={busy} onClick={() => void cancelPendingStripePayment()}>
                  {busy ? "Cancelling payment…" : "Cancel this payment"}
                </Button>
              )}
              {canRetry && (
                <div className="payment-failed">
                  <div className="status-icon status-icon-failed">!</div>
                  <h3>Payment {payment.status.toLowerCase()}</h3>
                  <p>Your order is ready for another payment attempt.</p>
                  {payment.method === "BAKONG" && payment.status === "EXPIRED" && (
                    <Button disabled={busy} onClick={() => void beginPayment("BAKONG")}>Generate new QR</Button>
                  )}
                  <Button variant="outline" disabled={busy} onClick={retryPayment}>Choose payment method <ArrowRight size={15} /></Button>
                </div>
              )}
              {payment.status === "PAID" && <div className="payment-success-inline"><BadgeCheck size={22} /><span><strong>Payment verified</strong><small>We’re loading your confirmed order…</small></span>{error && <Button variant="outline" onClick={() => void refreshPayment(payment.id)}>Reload order</Button>}</div>}
            </div>
            {order && <OrderSummary order={order} />}
          </section>
        )}

        {step === "complete" && order && payment && (
          <section className="complete-layout">
            <div className="complete-card">
              <div className="success-mark"><Check size={28} /></div>
              <span className="eyebrow muted">PAYMENT CONFIRMED</span>
              <h2>It’s yours. Thank you.</h2>
              <p>Your payment has been verified and your order is on its way to being prepared.</p>
              <div className="complete-details">
                <span>Order <strong>#{shortId(order.id)}</strong></span>
                <span>Status <strong className="paid-label"><span />{order.status}</strong></span>
                <span>Paid with <strong>{payment.method === "BAKONG" ? "Bakong KHQR" : "Stripe"}</strong></span>
                <span>Total <strong>{formatMoney(Number(order.total), order.currency)}</strong></span>
              </div>
              <Button className="button button-dark full-width" onClick={() => {
                setCart({});
                setStep("shop");
                setNotice("");
                writeStorefrontHistoryStep("shop");
              }}>Continue shopping <ArrowRight size={16} /></Button>
            </div>
            <OrderSummary order={order} />
          </section>
        )}
      </div>

      {step === "shop" && (
        <section className="trust-strip" id="how-it-works">
          <div><ShieldCheck size={19} /><span><strong>Protected payments</strong><small>Verified by Stripe or Bakong</small></span></div>
          <div><PackageCheck size={19} /><span><strong>Clear order totals</strong><small>Calculated by the Order Service</small></span></div>
          <div><LockKeyhole size={19} /><span><strong>Private by design</strong><small>Card data stays with Stripe</small></span></div>
        </section>
      )}
      {(step === "shop" || step === "complete") && (
        <footer className="site-footer"><a className="brand brand-footer" href="/pay"><span className="brand-mark"><Image src="/istad-seal.png" alt="" width={39} height={39} /></span><span className="brand-copy"><strong>ISTAD</strong><small>MARKET</small></span></a><span>Thoughtful finds. A safer way to pay.</span><span>© 2026 ISTAD Market</span></footer>
      )}
    </main>
  );
}

function OrderSummary({ order }: { order: Order }) {
  const itemCount = (order.items ?? []).reduce((total, item) => total + item.quantity, 0);

  return (
    <Card className="order-summary">
      <div className="order-summary-head">
        <div>
          <span className="eyebrow muted">ORDER SUMMARY</span>
          <h3>#{shortId(order.id)}</h3>
        </div>
        <Badge variant="secondary" className="summary-count">{itemCount} {itemCount === 1 ? "item" : "items"}</Badge>
      </div>
      <span className="order-status"><span />{order.status}</span>
      <div className="summary-items">
        {(order.items ?? []).map((item) => (
          <div className="summary-line" key={item.productId}>
            <div className="summary-thumb" aria-hidden="true"><Smartphone size={21} strokeWidth={1.8} /></div>
            <div className="summary-copy">
              <strong>{item.name}</strong>
              <small>Qty {item.quantity} <span aria-hidden="true">·</span> {formatMoney(Number(item.price), order.currency)} each</small>
            </div>
            <span className="summary-line-total">{formatMoney(Number(item.subTotal), order.currency)}</span>
          </div>
        ))}
      </div>
      <div className="summary-total"><span>Order total</span><strong>{formatMoney(Number(order.total), order.currency)}</strong></div>
      <div className="summary-foot"><LockKeyhole size={14} /> Verified order total</div>
    </Card>
  );
}
