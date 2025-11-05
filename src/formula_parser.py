"""
FormulaParser - Spreadsheet-like formula evaluation for notes

Supports formulas in notes like:
- SUM(values)
- AVERAGE(values)
- COUNT(values)
- Custom calculations
- References to other notes' values

Example usage in notes:
```
Total Revenue: `=SUM(1200, 800, 1500)` = $3500
Average Rate: `=AVERAGE(50, 60, 55)` = $55/hr
```
"""

import re
import logging
from typing import Any, Dict, List, Optional, Union, Tuple
from decimal import Decimal
import operator

logger = logging.getLogger(__name__)


class FormulaParser:
    """Parse and evaluate spreadsheet-like formulas in notes"""

    def __init__(self, vault_context=None):
        """
        Initialize formula parser.

        Args:
            vault_context: Optional VaultContext for cross-note references
        """
        self.context = vault_context
        self.functions = {
            'SUM': self._func_sum,
            'AVERAGE': self._func_average,
            'AVG': self._func_average,
            'COUNT': self._func_count,
            'MIN': self._func_min,
            'MAX': self._func_max,
            'ROUND': self._func_round,
            'IF': self._func_if,
            'CONCAT': self._func_concat,
        }
        logger.info("Initialized FormulaParser")

    def parse_note(self, content: str) -> str:
        """
        Parse and evaluate all formulas in note content.

        Args:
            content: Note content with formulas

        Returns:
            Content with evaluated formulas
        """
        # Find all formula patterns: `=FORMULA`
        pattern = r'`=([^`]+)`'

        def replace_formula(match):
            formula = match.group(1).strip()
            try:
                result = self.evaluate(formula)
                return f"`={formula}` → **{result}**"
            except Exception as e:
                logger.error(f"Error evaluating formula '{formula}': {e}")
                return match.group(0) + f" (Error: {e})"

        return re.sub(pattern, replace_formula, content)

    def evaluate(self, formula: str) -> Union[int, float, str]:
        """
        Evaluate a single formula.

        Args:
            formula: Formula string (without the = prefix)

        Returns:
            Evaluated result
        """
        formula = formula.strip()

        # Check if it's a function call
        func_match = re.match(r'([A-Z_]+)\(([^)]*)\)', formula, re.IGNORECASE)
        if func_match:
            func_name = func_match.group(1).upper()
            args_str = func_match.group(2)

            if func_name in self.functions:
                # Parse arguments
                args = self._parse_args(args_str)
                return self.functions[func_name](args)
            else:
                raise ValueError(f"Unknown function: {func_name}")

        # Simple arithmetic expression
        try:
            return self._eval_expression(formula)
        except Exception as e:
            raise ValueError(f"Invalid formula: {e}")

    def _parse_args(self, args_str: str) -> List[Any]:
        """Parse function arguments"""
        if not args_str.strip():
            return []

        # Split by comma, but respect nested function calls
        args = []
        current_arg = ""
        paren_depth = 0

        for char in args_str:
            if char == '(':
                paren_depth += 1
                current_arg += char
            elif char == ')':
                paren_depth -= 1
                current_arg += char
            elif char == ',' and paren_depth == 0:
                args.append(current_arg.strip())
                current_arg = ""
            else:
                current_arg += char

        if current_arg.strip():
            args.append(current_arg.strip())

        # Evaluate each argument
        evaluated_args = []
        for arg in args:
            # Check if it's a nested function
            if re.match(r'[A-Z_]+\(', arg, re.IGNORECASE):
                evaluated_args.append(self.evaluate(arg))
            # Check if it's a number
            elif self._is_number(arg):
                evaluated_args.append(self._to_number(arg))
            # String literal
            elif arg.startswith('"') and arg.endswith('"'):
                evaluated_args.append(arg[1:-1])
            # Reference to another cell/value (future feature)
            else:
                # Try to evaluate as expression
                try:
                    evaluated_args.append(self._eval_expression(arg))
                except:
                    # Treat as string
                    evaluated_args.append(arg)

        return evaluated_args

    def _eval_expression(self, expr: str) -> Union[int, float]:
        """Safely evaluate arithmetic expression"""
        # Remove whitespace
        expr = expr.replace(' ', '')

        # Security: only allow numbers and basic operators
        if not re.match(r'^[\d\.\+\-\*/\(\)]+$', expr):
            raise ValueError(f"Invalid expression: {expr}")

        # Evaluate using eval (restricted to safe operations)
        try:
            result = eval(expr, {"__builtins__": {}}, {})
            return result
        except Exception as e:
            raise ValueError(f"Evaluation error: {e}")

    def _is_number(self, value: str) -> bool:
        """Check if string is a number"""
        try:
            float(value)
            return True
        except ValueError:
            return False

    def _to_number(self, value: Union[str, int, float]) -> Union[int, float]:
        """Convert value to number"""
        if isinstance(value, (int, float)):
            return value
        try:
            # Try int first
            if '.' not in str(value):
                return int(value)
            return float(value)
        except ValueError:
            raise ValueError(f"Cannot convert '{value}' to number")

    # Built-in functions

    def _func_sum(self, args: List[Any]) -> Union[int, float]:
        """SUM function"""
        if not args:
            return 0
        return sum(self._to_number(arg) for arg in args)

    def _func_average(self, args: List[Any]) -> float:
        """AVERAGE function"""
        if not args:
            return 0.0
        numbers = [self._to_number(arg) for arg in args]
        return sum(numbers) / len(numbers)

    def _func_count(self, args: List[Any]) -> int:
        """COUNT function"""
        return len(args)

    def _func_min(self, args: List[Any]) -> Union[int, float]:
        """MIN function"""
        if not args:
            return 0
        return min(self._to_number(arg) for arg in args)

    def _func_max(self, args: List[Any]) -> Union[int, float]:
        """MAX function"""
        if not args:
            return 0
        return max(self._to_number(arg) for arg in args)

    def _func_round(self, args: List[Any]) -> Union[int, float]:
        """ROUND function - ROUND(value, decimals)"""
        if len(args) < 1:
            raise ValueError("ROUND requires at least 1 argument")

        value = self._to_number(args[0])
        decimals = int(args[1]) if len(args) > 1 else 0

        return round(value, decimals)

    def _func_if(self, args: List[Any]) -> Any:
        """IF function - IF(condition, true_value, false_value)"""
        if len(args) != 3:
            raise ValueError("IF requires 3 arguments: condition, true_value, false_value")

        condition = args[0]
        true_value = args[1]
        false_value = args[2]

        # Evaluate condition
        if isinstance(condition, bool):
            result = condition
        elif isinstance(condition, (int, float)):
            result = condition != 0
        elif isinstance(condition, str):
            # Try to evaluate as comparison expression
            # For now, just check if non-empty
            result = bool(condition)
        else:
            result = bool(condition)

        return true_value if result else false_value

    def _func_concat(self, args: List[Any]) -> str:
        """CONCAT function - concatenate strings"""
        return ''.join(str(arg) for arg in args)

    def extract_formulas(self, content: str) -> List[Dict[str, str]]:
        """
        Extract all formulas from content without evaluating.

        Args:
            content: Note content

        Returns:
            List of formula dictionaries with 'formula' and 'location'
        """
        pattern = r'`=([^`]+)`'
        formulas = []

        for match in re.finditer(pattern, content):
            formulas.append({
                'formula': match.group(1).strip(),
                'start': match.start(),
                'end': match.end(),
                'raw': match.group(0)
            })

        return formulas

    def validate_formula(self, formula: str) -> Tuple[bool, Optional[str]]:
        """
        Validate a formula without executing it.

        Args:
            formula: Formula string

        Returns:
            Tuple of (is_valid, error_message)
        """
        try:
            self.evaluate(formula)
            return True, None
        except Exception as e:
            return False, str(e)


class PaymentCalculator:
    """Specialized calculator for payment/financial calculations in Money files"""

    def __init__(self, formula_parser: FormulaParser):
        """
        Initialize payment calculator.

        Args:
            formula_parser: FormulaParser instance
        """
        self.parser = formula_parser

    def calculate_total_revenue(self, payments: List[Dict[str, Any]]) -> float:
        """
        Calculate total revenue from payment records.

        Args:
            payments: List of payment dictionaries with 'amount' field

        Returns:
            Total revenue
        """
        amounts = [float(p.get('amount', 0)) for p in payments]
        return sum(amounts)

    def calculate_hourly_revenue(self, total_amount: float, hours: float) -> float:
        """
        Calculate effective hourly rate.

        Args:
            total_amount: Total payment amount
            hours: Total hours worked

        Returns:
            Hourly rate
        """
        if hours == 0:
            return 0.0
        return round(total_amount / hours, 2)

    def parse_payment_table(self, markdown_table: str) -> List[Dict[str, Any]]:
        """
        Parse a markdown payment table.

        Args:
            markdown_table: Markdown table string

        Returns:
            List of payment dictionaries
        """
        lines = markdown_table.strip().split('\n')
        if len(lines) < 3:  # Header + separator + at least one row
            return []

        # Parse header
        header_line = lines[0]
        headers = [h.strip() for h in header_line.split('|') if h.strip()]

        # Parse data rows (skip separator line)
        payments = []
        for line in lines[2:]:
            if not line.strip():
                continue

            cells = [c.strip() for c in line.split('|') if c.strip()]
            if len(cells) != len(headers):
                continue

            payment = {}
            for i, header in enumerate(headers):
                value = cells[i]

                # Try to parse amount
                if header.lower() in ['amount', 'payment', 'total']:
                    # Remove currency symbols and commas
                    value = re.sub(r'[^\d\.]', '', value)
                    try:
                        payment[header.lower()] = float(value)
                    except ValueError:
                        payment[header.lower()] = value
                else:
                    payment[header.lower()] = value

            payments.append(payment)

        return payments

    def format_currency(self, amount: float, symbol: str = '$') -> str:
        """Format amount as currency"""
        return f"{symbol}{amount:,.2f}"
