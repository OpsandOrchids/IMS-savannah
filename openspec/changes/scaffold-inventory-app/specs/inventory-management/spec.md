# Spec Delta

## Purpose

Lets Crafty Yarn staff record yarn products, their suppliers and categories, and every stock movement, so quantity on hand is always explainable and low stock is visible.

## ADDED Requirements

### Requirement: Product catalogue
The system SHALL store yarn products with a unique SKU, name, category, supplier, fibre, weight class, colour, unit price, quantity on hand and reorder level.

#### Scenario: Create a product
- **WHEN** an authenticated user submits a product with all required fields and a SKU not already in use
- **THEN** the product is saved with a quantity on hand of zero and appears in the product list

#### Scenario: Duplicate SKU rejected
- **WHEN** an authenticated user submits a product whose SKU already exists
- **THEN** the product is not saved and the form shows a SKU uniqueness error

### Requirement: Categories and suppliers
The system SHALL let users create, edit and list categories and suppliers, and SHALL prevent deleting a category or supplier that still has products.

#### Scenario: Delete an unused supplier
- **WHEN** a user deletes a supplier with no products
- **THEN** the supplier is removed

#### Scenario: Delete a supplier in use
- **WHEN** a user deletes a supplier that still has products
- **THEN** the deletion is refused and the user is told which products reference it

### Requirement: Stock changes only through movements
The system SHALL change a product's quantity on hand only by recording a stock movement of type receive, consume or adjust, each with a quantity, timestamp, user and optional note.

#### Scenario: Receive stock
- **WHEN** a user records a receive movement of 10 for a product with 5 on hand
- **THEN** the product's quantity on hand becomes 15 and the movement appears in its history

#### Scenario: Direct quantity edit not possible
- **WHEN** a user edits a product's details
- **THEN** the quantity on hand field is read-only

### Requirement: No negative stock
The system SHALL reject a consume or adjust movement that would make quantity on hand negative.

#### Scenario: Over-consumption rejected
- **WHEN** a user records a consume movement of 8 for a product with 5 on hand
- **THEN** the movement is not saved, quantity stays 5 and an error explains the shortfall

### Requirement: Low-stock report
The system SHALL provide a view listing every product whose quantity on hand is at or below its reorder level, ordered by shortfall.

#### Scenario: Product reaches reorder level
- **WHEN** a product with reorder level 4 drops to 4 on hand
- **THEN** it appears in the low-stock view

#### Scenario: Product above reorder level
- **WHEN** a product has more on hand than its reorder level
- **THEN** it does not appear in the low-stock view

### Requirement: Authenticated access
The system SHALL require login for every inventory page and the admin; only staff users SHALL access the admin.

#### Scenario: Anonymous visitor
- **WHEN** an unauthenticated visitor requests any inventory page
- **THEN** they are redirected to the login page

#### Scenario: Non-staff user opens admin
- **WHEN** a logged-in non-staff user requests the admin
- **THEN** access is denied
