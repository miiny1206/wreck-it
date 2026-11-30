---
id: S1
title: Returning shopper finds a product and reaches checkout
entry: app icon, cold start, signed in, onboarding done
always: yes
touches:
  - src/screens/home/**
  - src/screens/search/**
  - src/screens/product/**
  - src/screens/cart/**
  - src/api/cart*
---

Goal: find a medium black T-shirt under 30 in the store currency and get to the checkout page.

Steps: cold start from the icon, search "t-shirt", filter colour black and size M, sort by price,
open the first result, pick size M, add to cart, open the cart, change quantity to 2, go to checkout.

## Checkpoints
- C1 Home shows content within 3 s on a normal network, no white or black flash (visual_watch.py)
- C2 Search results match the query and the filters; the count matches the web store (web)
- C3 Product page shows the price and stock for the chosen size (API response)
- C4 The cart badge and the cart total update after add and after the quantity change (API response)
- C5 Checkout opens with the same items and total as the cart (web checkout)

## Runs
