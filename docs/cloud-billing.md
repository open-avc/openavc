# Billing

This page covers what OpenAVC Cloud costs, approving the cost of a new space, optional OpenAVC
support, billing frequency, payment methods, invoices and credits, and removing spaces. Prices
are on the [pricing page](https://openavc.com/pricing), and the terms are in the
[billing and cancellation policy](https://openavc.com/cloud-billing).

Open **Billing** in the portal's left menu.

## What Cloud costs

Every account's first space is free. Each space after it has one flat price, which depends on
whether you are billed annually or monthly. Every Cloud feature is included with every space. A
free account has an allowance of AI Assistant use, and adding a paid space lifts it
([How AI Usage Works](how-ai-usage-works.md)). OpenAVC support is optional and charged separately
([OpenAVC support](#openavc-support)).

A space counts while its system is paired, whether the system is online or offline. An unpaired
space is not counted.

The top of **Billing** shows how many Cloud spaces the account has and what it pays:

- **No payment needed for your current Cloud usage**, when every space is within the free
  allowance.
- The yearly or monthly total, with the Cloud and support amounts under it, once a paid
  subscription has started.
- **Includes 1 free Cloud space.** Some accounts include more free spaces. The number shown is
  the account's own.

On an AV Integrator account, every customer's spaces count together on one bill, and the free
allowance is shared across your customers. Your customers never see OpenAVC's prices. They
contact you about pricing.

## Who can see and change billing

| Role | What they can do |
|------|------------------|
| **Owner** | Everything below, and the only one who changes support, billing frequency, the payment method and the billing details. |
| **Admin** (your team) | Opens **Billing** and reads the invoices. Approves the cost of a new paid space, and of a customer's request, and gets its pairing code. |
| **View only** (your team) | Opens **Billing** and reads the invoices. Gets no pairing code. |
| An organization's people | No **Billing** page. On an AV Integrator account, a customer's admin can [ask you for a space](#when-a-customer-asks-for-a-space). |

An admin or view-only person reads "Only the account owner can change subscriptions." on
**Billing**.

## Approve the cost of a new space

1. Click **Add System** at the top of **Systems**, or **Connect another space** on **Billing**.
   Choose the **Organization** if you have more than one, and click **Review Cloud cost**. When the
   organization has an unpaired space, first choose **A new space** or that space under **Space**.
2. When the space is within your free allowance, the card shows **No Cloud charge** and the
   pairing token at once
   ([Getting Started](cloud-getting-started.md#3-generate-a-pairing-token)). Otherwise **Review Cloud
   cost before pairing** shows the space count before and after, the added cost, the renewal
   total and **Approved limit for this connection**, the most it can be charged.
3. Click **Approve cost and get pairing code**. If the account has no payment method yet, a Stripe
   page opens to save a card or bank account. Click **Save**, and you return to the portal.
4. The pairing code is shown in the card, and on **Billing** under **Ready to connect your space**
   until it is used. Paste it into the system's Programmer under **Cloud Connection** within 15
   minutes.

Nothing is charged until the system connects. The first paid space starts the subscription: it
covers every space above your free allowance, and the day it connects becomes the renewal date.
Each later space is charged for the time left until the renewal date. A code that is never used
costs nothing: click **Cancel approval** to withdraw it.

One paid approval is handled at a time. Until the code is used or cancelled, approving another
paid space shows "Finish the current connection or billing change in Billing before approving
another paid space."

An approved code stops working if the connection would cost more than **Approved limit for this
connection** when the system connects, or if the account's payment method changes before the code
is used. Pairing is refused, and the space needs a new approval: review and approve it again on
**Systems**. A payment method change also emails the owner "Your space needs a new connection
approval".

## When a customer asks for a space

On an AV Integrator account, a customer's admin can ask you to add a space:

1. They open **Systems**, click **Request a space** under **Space requests**, enter the **Space
   name**, a building and any notes, and click **Send request**. The request shows **Awaiting
   approval** until you act on it, and they can cancel it until then.
2. Your **Dashboard** shows how many requests are waiting. Open **Systems**, find the request under
   **Space requests**, and click **Review and approve** to see the cost, or **Decline**.
3. Click **Approve cost and get pairing code**. You and your customer both see the code under the
   request. It is valid for 7 days. Your customer pastes it into the system's Programmer under
   **Cloud Connection**.

The space is charged when it connects, as above. **Cancel request and code** withdraws an approved
request whose code has not been used. A customer's viewer cannot request a space.

## OpenAVC support

OpenAVC support is help from OpenAVC with OpenAVC setup, programming and troubleshooting
([support pricing](https://openavc.com/pricing#support)). It is chosen space by space, for paired
spaces only.

1. On **Billing**, under **OpenAVC support (optional)**, tick the spaces to cover. **Find a space**
   narrows the list. On an AV Integrator account the spaces are grouped by customer, and each
   group has **Select all spaces** and **Clear selection**.
2. Each space shows **To add**, **Covered** or **To remove**. **Subscription estimate** shows the
   Cloud and support amounts. Each customer organization with support has its own minimum, shown
   as **Support minimum adjustment** when its spaces come to less.
3. Click **Review changes**. The review shows the new total, what is due now or credited for the
   rest of the billing period, and the spaces under **Add support** and **Remove support**.
4. Click **Confirm changes**. When this starts the subscription, the button is **Continue to
   payment**, and on automatic bank payment it is **Confirm bank payment**.

Nothing changes until you confirm. Added support starts once the payment succeeds. Removed
support ends at once, and its unused time becomes credit. Unpairing a space ends its support, and
reconnecting the space does not restore it.

## Billing frequency

A new account is billed annually. For monthly billing from the first paid space, choose **Monthly
billing** under **Billing frequency** on **Billing**, click **Review changes** and confirm before
you approve that space. Nothing is charged for the change.

To change it once you pay by card, choose the other one and click **Review changes**: a new
billing period starts when you confirm, the unused time already paid is credited, and the review
shows the exact amount. On invoice or automatic bank payment, email support@openavc.com to change
it.

## Payment method

The **Payment method** card shows the current method: **Card**, **Automatic bank payment ending**
in the account's last four digits, or **Invoice** with its payment terms. On a free account it is
folded under **Payment options**.

- **Update card** opens a Stripe page to change the card and billing address.
- **Change payment method** opens a form: the **Payment method**, **Legal organization name**,
  **Billing email**, **US billing address**, an optional **Purchase order** and the billing
  frequency.
- **Edit billing details** changes the name, address and purchase order on future invoices.
  Invoices already issued keep theirs.

Prices are in US dollars, and payments are handled by Stripe.

### Automatic bank payment (ACH)

1. Choose **Automatic bank payment (ACH)** and click **Continue to payment setup**. A Stripe page
   opens: choose your bank, or **Enter bank details manually**, and click **Set up bank account**.
2. When the account is checked with a small deposit, the card shows "Verify the small deposits in
   your bank account to finish setup." The deposit can take 1 to 2 business days. When it arrives,
   click **Verify bank account** and enter the six-character code from your bank statement.
3. Once the card shows **Payment method verified**, click **Review payment method change** and
   confirm.

The first bank payment must clear, which can take several business days, before new paid service
starts. The time spent waiting is credited, and the renewal date does not move. After a
successful first payment, later spaces and support start while their payment is processing.

### Invoice billing

1. Choose **Invoice billing, subject to approval**, add any **Purchasing notes**, and click
   **Request invoice billing**. The card shows "Invoice billing requested. OpenAVC will review your
   purchasing details."
2. Once approved, the card shows the payment terms (for example Net 30), the monthly spending
   limit and whether you are billed annually or monthly. The spending limit is a ceiling, not your
   bill.
3. Click **Review payment method change** and confirm.

On invoice billing, a space can connect before the invoice is paid. Spaces and support added
during a billing period go on a monthly adjustment invoice. To switch from invoice billing to
automatic payment, pay any outstanding invoices first. **Cancel payment method request** withdraws
a request that has not been confirmed.

## Invoices and credits

**Invoices and credits** on **Billing** lists each invoice, newest first, with its date, total and
status:

| Status | Meaning |
|--------|---------|
| **Paid** | The payment was collected. |
| **Awaiting payment** | Not paid yet. The remaining amount and due date are shown under it. |
| **Bank payment processing** | A bank payment is on its way. You do not need to pay again. |
| **Settled with account credit** | Paid from credit on the account. |
| **Fully credited** | Reduced to nothing by a credit before it was paid. |
| **Voided** | Cancelled. Nothing is due. |

Under each invoice are what changed, any credit applied, the payment collected, **View invoice**
with its number to open and pay it, and **Space breakdown**, which lists the spaces and support it
covers. Above the list are the **Credit toward your next invoice** and the **Next billing date**.
**Refresh invoices** checks for new invoices.

Credit is applied to future invoices. It is not paid out as a refund. To ask for a refund or a
correction, email support@openavc.com with your organization and the invoice number.

## Remove a space or stop paying

Unpair the space: click **Remove** on its row in **Systems**, or **Unpair System** on its page.
Before you confirm, the dialog shows the bill after removal and the estimated credit. The bill is
reduced at once, and unused paid time becomes credit toward future invoices. A system that is
switched off or offline stays paired and is still counted.

To stop paying altogether, unpair the spaces above your free allowance and remove all support.
Your account stays open, and spaces within your free allowance stay connected.

## When a payment does not go through

The account owner is emailed "Your subscription payment needs attention", and every page of the
portal shows "A payment did not go through. Open Billing to update your payment details." Other
people on your team read "A payment needs attention. Ask your account owner to check Billing."

Your spaces stay connected. Update the card with **Update card**, or open the invoice with **View
invoice** and pay it there.

## Accept a transfer from your integrator

When your integrator [transfers your organization](cloud-organizations.md#transfer-a-client-to-an-account-of-its-own)
to an account of its own, its admin is emailed "OpenAVC: (organization) account transfer
offered" with a link to the review.

1. Choose the billing frequency and click **Review Cloud cost**. The review shows how many spaces
   move, how many are included at no charge, and the yearly or monthly cost.
2. To pay by invoice or bank account instead of a card, click **Request invoice or bank payment**
   first ([Payment method](#payment-method)).
3. Tick **I accept responsibility for this account and the Cloud cost shown.** and click the
   button under it: **Accept and transfer account** when nothing is due, otherwise **Accept and
   continue to secure payment**, **Accept and start bank payment** or **Accept transfer and invoice
   terms**.

You become the account owner, and your integrator no longer has access. OpenAVC support can be
added afterwards on **Billing**. **Cancel transfer** on the review cancels it, and
the spaces and billing stay with your integrator.

## More about the cloud

- [OpenAVC Cloud Overview](cloud-overview.md): what the cloud adds and what a system needs
- [Getting Started with OpenAVC Cloud](cloud-getting-started.md): from a new account to a
  connected system
- [Organizations and Teams](cloud-organizations.md): clients, buildings, inviting people and roles
- [How AI Usage Works](how-ai-usage-works.md): the AI Assistant on free and paid accounts
