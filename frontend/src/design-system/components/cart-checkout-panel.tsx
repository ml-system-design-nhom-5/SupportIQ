/**
 * Simulated checkout panel of the shopping cart screen (ADR-0038).
 */
import { CreditCard, Info } from "lucide-react";
import type { ReactNode } from "react";

import { InlineMessage } from "@/design-system/components/inline-message";
import { MoneyText } from "@/design-system/components/money-text";
import type { Money } from "@/design-system/format/money";
import { formatCount } from "@/design-system/format/number";
import { Button } from "@/design-system/primitives/button";
import { MenuSelect, type MenuSelectOption } from "@/design-system/primitives/menu-select";
import { Panel } from "@/design-system/primitives/panel";
import { PanelHeader } from "@/design-system/primitives/panel-header";
import { PanelSection } from "@/design-system/primitives/panel-section";

/** Props of {@link CartCheckoutPanel}. */
type CartCheckoutPanelProps = {
  readonly itemCount: number;
  readonly subtotal: Money;
  readonly paymentMethodOptions: readonly MenuSelectOption<string>[];
  readonly selectedPaymentMethod: string;
  readonly onSelectPaymentMethod: (method: string) => void;
  readonly isPending: boolean;
  readonly errorBanner?: ReactNode;
  readonly onPlaceOrder: () => void;
};

/**
 * Render the simulated demo checkout card.
 *
 * @param props - Totals, demo payment method options, pending state, and submit callback.
 * @returns The checkout panel.
 */
export function CartCheckoutPanel({
  itemCount,
  subtotal,
  paymentMethodOptions,
  selectedPaymentMethod,
  onSelectPaymentMethod,
  isPending,
  errorBanner,
  onPlaceOrder,
}: CartCheckoutPanelProps) {
  return (
    <Panel as="section" label="Order summary">
      <PanelHeader icon={CreditCard} level={2} title="Simulated checkout" />
      <PanelSection>
        <div className="flex items-center justify-between gap-4 text-base">
          <span className="text-text-muted">
            Subtotal ({formatCount(itemCount)} {itemCount === 1 ? "item" : "items"})
          </span>
          <span className="text-lg font-semibold text-text">
            <MoneyText money={subtotal} />
          </span>
        </div>
        <div className="flex flex-col gap-2">
          <span className="text-sm font-medium text-text">Payment method (demo only)</span>
          <div>
            <MenuSelect
              label="Payment method"
              options={paymentMethodOptions}
              value={selectedPaymentMethod}
              onChange={onSelectPaymentMethod}
            />
          </div>
        </div>
        <InlineMessage tone="muted" icon={Info}>
          Simulated demo order — no real payment or delivery occurs.
        </InlineMessage>
        {errorBanner ?? null}
        <Button
          variant="primary"
          size="lg"
          width="full"
          isPending={isPending}
          onClick={onPlaceOrder}
        >
          {isPending ? "Placing demo order…" : "Place demo order"}
        </Button>
      </PanelSection>
    </Panel>
  );
}
