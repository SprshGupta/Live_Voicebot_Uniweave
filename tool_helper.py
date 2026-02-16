# import json
# from typing import Optional, Dict, Any, Tuple, List, Union
# import textwrap
# import re
# from src.logger import get_logger, logging

# # =====================================================================
# # REDIS & KEY MATCHING UTILITIES
# # =====================================================================

# def find_matching_key(keys, email_substring: Optional[str]) -> Optional[str]:
#     """
#     If email_substring provided, prefer an exact match, then suffix match, then substring match.
#     Otherwise, prefer any key that contains '@' or return the first key.
#     """
#     if not keys:
#         return None
#     if email_substring:
#         # exact match
#         if email_substring in keys:
#             return email_substring
#         # suffix match (e.g., "config:super_admin@whilter.ai")
#         suffix_matches = [k for k in keys if k.endswith(email_substring)]
#         if suffix_matches:
#             return suffix_matches[0]
#         # substring match
#         substr_matches = [k for k in keys if email_substring in k]
#         if substr_matches:
#             return substr_matches[0]
#         return None

#     # no email provided: prefer any email-like key
#     email_like = [k for k in keys if "@" in k]
#     return email_like[0] if email_like else keys[0]


# def safe_json_load(s: str) -> Optional[Dict[str, Any]]:
#     """Auto-balance braces and parse JSON"""
#     opens, closes = s.count("{"), s.count("}")
#     if opens > closes:
#         s = s + "}" * (opens - closes)
#     try:
#         return json.loads(s)
#     except Exception:
#         return None


# def sanitize_tool_name(tool_name: str) -> str:
#     """
#     Sanitize tool name to be a valid Python function name.
#     - Replace spaces with underscores
#     - Remove special characters except underscores
#     - Ensure it doesn't start with a number

#     Args:
#         tool_name: Original tool name (may contain spaces, special chars)

#     Returns:
#         Sanitized tool name safe for Python function names

#     Examples:
#         "Fetch Account Details" -> "Fetch_Account_Details"
#         "add-contacts" -> "add_contacts"
#         "create cart!" -> "create_cart"
#         "123tool" -> "_123tool"
#     """
#     # Replace spaces and hyphens with underscores
#     sanitized = tool_name.replace(" ", "_").replace("-", "_")

#     # Remove any characters that aren't alphanumeric or underscore
#     sanitized = re.sub(r'[^a-zA-Z0-9_]', '', sanitized)

#     # Ensure it doesn't start with a number
#     if sanitized and sanitized[0].isdigit():
#         sanitized = "_" + sanitized

#     # If empty after sanitization, use a default
#     if not sanitized:
#         sanitized = "tool_function"

#     return sanitized


# # =====================================================================
# # TYPE MAPPING AND VALIDATION
# # =====================================================================

# def get_python_type_hint(param_type: str) -> str:
#     """
#     Map JSON schema types to Python type hints.

#     Args:
#         param_type: JSON schema type (string, array, object, integer, boolean, number)

#     Returns:
#         Python type hint as string
#     """
#     type_mapping = {
#         "string": "str",
#         "array": "list",
#         "object": "dict",
#         "integer": "int",
#         "number": "float",
#         "boolean": "bool"
#     }
#     return type_mapping.get(param_type.lower(), "Any")


# def generate_type_validation(param_name: str, param_type: str, required: bool) -> str:
#     """
#     Generate runtime type validation code for a parameter.

#     Args:
#         param_name: Name of the parameter
#         param_type: JSON schema type
#         required: Whether the parameter is required

#     Returns:
#         Python code string for validation
#     """
#     python_type = get_python_type_hint(param_type)

#     validation_code = []

#     # Check for None if required
#     if required:
#         validation_code.append(
#             f'if {param_name} is None:\n'
#             f'        raise ValueError(f"Parameter \'{param_name}\' is required but was not provided")'
#         )

#     # Type validation (skip if None and not required)
#     type_check_map = {
#         "str": "isinstance({param}, str)",
#         "list": "isinstance({param}, list)",
#         "dict": "isinstance({param}, dict)",
#         "int": "isinstance({param}, int)",
#         "float": "isinstance({param}, (int, float))",
#         "bool": "isinstance({param}, bool)",
#         "Any": None  # No validation for Any type
#     }

#     type_check = type_check_map.get(python_type)
#     if type_check:
#         if required:
#             validation_code.append(
#                 f'if not {type_check.format(param=param_name)}:\n'
#                 f'        raise TypeError(f"Parameter \'{param_name}\' must be of type {python_type}, got {{type({param_name}).__name__}}")'
#             )
#         else:
#             validation_code.append(
#                 f'if {param_name} is not None and not {type_check.format(param=param_name)}:\n'
#                 f'        raise TypeError(f"Parameter \'{param_name}\' must be of type {python_type}, got {{type({param_name}).__name__}}")'
#             )

#     return '\n    '.join(validation_code) if validation_code else ""


# # =====================================================================
# # TOOL CONFIGURATION EXTRACTION (REUSABLE)
# # =====================================================================

# def extract_parameters(tool_config: dict) -> Tuple[List[Dict[str, Any]], str]:
#     """
#     Extract parameter details including names, types, descriptions, and required flags.

#     Args:
#         tool_config: Tool configuration dictionary

#     Returns:
#         Tuple of (param_details_list, param_description_str)
#         - param_details_list: List of dicts with keys: name, type, description, required
#         - param_description_str: Formatted string with "param_name (type): description [required/optional]"
#     """
#     param_details = []
#     param_descriptions = []

#     # Try multiple possible parameter locations
#     raw_params = tool_config.get("parameters") or tool_config.get("dynamicParameters") or []

#     if isinstance(raw_params, list):
#         for p in raw_params:
#             if isinstance(p, dict) and p.get("name"):
#                 param_name = p.get("name")

#                 # Extract type from schema
#                 param_type = "string"  # default
#                 if "schema" in p and "type" in p["schema"]:
#                     param_type = p["schema"]["type"]

#                 # Extract description safely from multiple possible locations
#                 param_desc = ""
#                 if "schema" in p and "description" in p["schema"]:
#                     param_desc = p["schema"]["description"]
#                 elif "description" in p:
#                     param_desc = p["description"]

#                 # Extract required flag
#                 required = p.get("required", False)

#                 # Store detailed parameter info
#                 param_details.append({
#                     "name": param_name,
#                     "type": param_type,
#                     "description": param_desc,
#                     "required": required
#                 })

#                 # Format description with type and required info
#                 required_str = "required" if required else "optional"
#                 param_descriptions.append(
#                     f"{param_name} ({param_type}, {required_str}): {param_desc}"
#                 )

#     # Format all parameter descriptions
#     param_description_str = "\n    ".join(param_descriptions) if param_descriptions else "No parameters"

#     return param_details, param_description_str


# def extract_headers(tool_config: dict) -> dict:
#     """
#     Extract and build headers dictionary from tool config.

#     Args:
#         tool_config: Tool configuration dictionary

#     Returns:
#         Dictionary of HTTP headers
#     """
#     headers = {}

#     # Extract from api.headers
#     api_headers = tool_config.get("api", {}).get("headers")
#     if isinstance(api_headers, dict):
#         headers.update(api_headers)

#     # Add auth token if present
#     auth_token = tool_config.get("authTokens", {}).get("toolsServiceApiKey")
#     if auth_token:
#         headers.setdefault("x-api-key", auth_token)

#     # Always set Content-Type
#     headers.setdefault("Content-Type", "application/json")

#     return headers


# def extract_base_url(base_url: str, tool_config: dict) -> str:
#     """
#     Extract base URL from tool config, trying multiple possible locations.

#     Args:
#         tool_config: Tool configuration dictionary

#     Returns:
#         Base URL string or empty string if not found
#     """
#     if not isinstance(tool_config, dict):
#         return ""
        
#     if base_url:
#         return base_url + tool_config.get("api", {}).get("endpoint", "")

#     return base_url


# def extract_http_method(tool_config: dict) -> str:
#     """
#     Extract HTTP method from tool config.

#     Args:
#         tool_config: Tool configuration dictionary

#     Returns:
#         HTTP method string (default: "POST")
#     """
#     return (
#         tool_config.get("api", {}).get("method")
#         or tool_config.get("http", {}).get("httpMethod")
#         or "POST"
#     )


# def extract_description(tool_config: dict) -> str:
#     """
#     Extract tool description from config.

#     Args:
#         tool_config: Tool configuration dictionary

#     Returns:
#         Description string
#     """
#     return tool_config.get("description", "")


# # =====================================================================
# # TOOL CODE GENERATION WITH TYPE VALIDATION
# # =====================================================================

# def generate_tool_template(
#     tool_name: str, 
#     tool_obj: dict, 
#     headers: dict, 
#     param_details: List[Dict[str, Any]], 
#     base_url: str, 
#     http_method: str, 
#     description: str, 
#     param_description: str
# ) -> str:
#     """
#     Generate function code for a tool with full type validation.

#     Args:
#         tool_name: Name of the tool (already sanitized)
#         tool_obj: Original tool config object
#         headers: HTTP headers dict
#         param_details: List of parameter detail dicts (name, type, description, required)
#         base_url: API base URL
#         http_method: HTTP method (GET/POST)
#         description: Tool description
#         param_description: Formatted parameter descriptions

#     Returns:
#         Complete Python function code as string
#     """
#     http_verb = http_method.lower()
#     url_literal = base_url or ""

#     # Generate function signature with proper type hints
#     if param_details:
#         sig_parts = []
#         for p in param_details:
#             python_type = get_python_type_hint(p["type"])
#             if p["required"]:
#                 sig_parts.append(f"{p['name']}: {python_type}")
#             else:
#                 sig_parts.append(f"{p['name']}: Optional[{python_type}] = None")
#         fn_params = ", " + ", ".join(sig_parts)
#     else:
#         fn_params = ""

#     # Generate validation code
#     validation_lines = []
#     for p in param_details:
#         validation = generate_type_validation(p["name"], p["type"], p["required"])
#         if validation:
#             validation_lines.append(validation)

#     validation_block = "\n    ".join(validation_lines) if validation_lines else "# No validation needed"

#     # Generate payload construction with type-aware handling
#     if param_details:
#         # Handle required and optional params separately
#         required_params = [f'"{p["name"]}": {p["name"]}' for p in param_details if p["required"]]
#         optional_params = [p["name"] for p in param_details if not p["required"]]

#         if required_params and optional_params:
#             payload_block = f"payload = {{\n        {', '.join(required_params)}\n    }}\n    " + \
#                           "\n    ".join([f'if {p} is not None:\n        payload["{p}"] = {p}' for p in optional_params])
#         elif required_params:
#             payload_block = f"payload = {{\n        {', '.join(required_params)}\n    }}"
#         else:
#             payload_block = "payload = {}\n    " + \
#                           "\n    ".join([f'if {p} is not None:\n        payload["{p}"] = {p}' for p in optional_params])
#     else:
#         payload_block = "payload = {}"

#     if http_verb == "post":
#         fn_code = textwrap.dedent(f'''@function_tool()
# async def {tool_name}(ctx: RunContext{fn_params}) -> dict:
#     """
#     {description}

#     Parameters:
#     {param_description}

#     Returns:
#         dict: API response with operation details
#     """
#     # Type validation
#     {validation_block}

#     # Prepare request
#     url = r"""{url_literal}"""
#     headers = {json.dumps(headers)}
#     {payload_block}

#     # Execute request
#     async with httpx.AsyncClient() as client:
#         response = await client.post(url, headers=headers, json=payload, timeout=100)
#         try:
#             data = response.json()
#         except Exception:
#             data = {{"error": "Invalid response", "status_code": getattr(response, "status_code", None)}}

#     return {{"operation": "{tool_name}", "request": payload, "response": data}}
# ''').strip()

#     elif http_verb == "get":
#         params_block = payload_block.replace("payload", "params")

#         fn_code = textwrap.dedent(f'''@function_tool()
# async def {tool_name}(ctx: RunContext{fn_params}) -> dict:
#     """
#     {description}

#     Parameters:
#     {param_description}

#     Returns:
#         dict: API response with operation details
#     """
#     # Type validation
#     {validation_block}

#     # Prepare request
#     url = r"""{url_literal}"""
#     headers = {json.dumps(headers)}
#     {params_block}

#     # Execute request
#     async with httpx.AsyncClient() as client:
#         response = await client.get(url, headers=headers, params=params, timeout=100)
#         try:
#             data = response.json()
#         except Exception:
#             data = {{"error": "Invalid response", "status_code": getattr(response, "status_code", None)}}

#     return {{"operation": "{tool_name}", "request": params, "response": data}}
# ''').strip()

#     elif http_verb == "patch":
#         # PATCH behaves like POST but uses PATCH method and json=payload
#         fn_code = textwrap.dedent(f'''@function_tool()
# async def {tool_name}(ctx: RunContext{fn_params}) -> dict:
#     """
#     {description}

#     Parameters:
#     {param_description}

#     Returns:
#         dict: API response with operation details
#     """
#     # Type validation
#     {validation_block}

#     # Prepare request
#     url = r"""{url_literal}"""
#     headers = {json.dumps(headers)}
#     {payload_block}

#     # Execute request
#     async with httpx.AsyncClient() as client:
#         response = await client.patch(url, headers=headers, json=payload, timeout=10)
#         try:
#             data = response.json()
#         except Exception:
#             data = {{"error": "Invalid response", "status_code": getattr(response, "status_code", None)}}

#     return {{"operation": "{tool_name}", "request": payload, "response": data}}
# ''').strip()

#     elif http_verb == "delete":
#         # DELETE may send a body (json=params) — you can change to params=params if desired
#         params_block = payload_block.replace("payload", "params")

#         fn_code = textwrap.dedent(f'''@function_tool()
# async def {tool_name}(ctx: RunContext{fn_params}) -> dict:
#     """
#     {description}

#     Parameters:
#     {param_description}

#     Returns:
#         dict: API response with operation details
#     """
#     # Type validation
#     {validation_block}

#     # Prepare request
#     url = r"""{url_literal}"""
#     headers = {json.dumps(headers)}
#     {params_block}

#     # Execute request
#     async with httpx.AsyncClient() as client:
#         # Sending JSON body with DELETE; change to params=params if the API expects query params
#         response = await client.delete(url, headers=headers, json=params, timeout=10)
#         try:
#             data = response.json()
#         except Exception:
#             data = {{"error": "Invalid response", "status_code": getattr(response, "status_code", None)}}

#     return {{"operation": "{tool_name}", "request": params, "response": data}}
# ''').strip()

#     else:
#         raise ValueError(f"Unsupported HTTP method: {http_verb}")

#     return fn_code









import json
from typing import Optional, Dict, Any, Tuple, List, Union
import textwrap
import re
# from src.logger import get_logger, logging
from indigo_bot.logger import get_logger, logging

# =====================================================================
# REDIS & KEY MATCHING UTILITIES
# =====================================================================

def find_matching_key(keys, email_substring: Optional[str]) -> Optional[str]:
    """
    If email_substring provided, prefer an exact match, then suffix match, then substring match.
    Otherwise, prefer any key that contains '@' or return the first key.
    """
    if not keys:
        return None
    if email_substring:
        # exact match
        if email_substring in keys:
            return email_substring
        # suffix match (e.g., "config:super_admin@whilter.ai")
        suffix_matches = [k for k in keys if k.endswith(email_substring)]
        if suffix_matches:
            return suffix_matches[0]
        # substring match
        substr_matches = [k for k in keys if email_substring in k]
        if substr_matches:
            return substr_matches[0]
        return None

    # no email provided: prefer any email-like key
    email_like = [k for k in keys if "@" in k]
    return email_like[0] if email_like else keys[0]


def safe_json_load(s: str) -> Optional[Dict[str, Any]]:
    """Auto-balance braces and parse JSON"""
    opens, closes = s.count("{"), s.count("}")
    if opens > closes:
        s = s + "}" * (opens - closes)
    try:
        return json.loads(s)
    except Exception:
        return None


def sanitize_tool_name(tool_name: str) -> str:
    """
    Sanitize tool name to be a valid Python function name.
    - Replace spaces with underscores
    - Remove special characters except underscores
    - Ensure it doesn't start with a number

    Args:
        tool_name: Original tool name (may contain spaces, special chars)

    Returns:
        Sanitized tool name safe for Python function names

    Examples:
        "Fetch Account Details" -> "Fetch_Account_Details"
        "add-contacts" -> "add_contacts"
        "create cart!" -> "create_cart"
        "123tool" -> "_123tool"
    """
    # Replace spaces and hyphens with underscores
    sanitized = tool_name.replace(" ", "_").replace("-", "_")

    # Remove any characters that aren't alphanumeric or underscore
    sanitized = re.sub(r'[^a-zA-Z0-9_]', '', sanitized)

    # Ensure it doesn't start with a number
    if sanitized and sanitized[0].isdigit():
        sanitized = "_" + sanitized

    # If empty after sanitization, use a default
    if not sanitized:
        sanitized = "tool_function"

    return sanitized


# =====================================================================
# TYPE MAPPING AND VALIDATION
# =====================================================================

def get_python_type_hint(param_type: str) -> str:
    """
    Map JSON schema types to Python type hints.

    Args:
        param_type: JSON schema type (string, array, object, integer, boolean, number)

    Returns:
        Python type hint as string
    """
    type_mapping = {
        "string": "str",
        "array": "list",
        "object": "dict",
        "integer": "int",
        "number": "float",
        "boolean": "bool"
    }
    return type_mapping.get(param_type.lower(), "Any")


def generate_type_validation(param_name: str, param_type: str, required: bool) -> str:
    """
    Generate runtime type validation code for a parameter.

    Args:
        param_name: Name of the parameter
        param_type: JSON schema type
        required: Whether the parameter is required

    Returns:
        Python code string for validation
    """
    python_type = get_python_type_hint(param_type)

    validation_code = []

    # Check for None if required
    if required:
        validation_code.append(
            f'if {param_name} is None:\n'
            f'        raise ValueError(f"Parameter \'{param_name}\' is required but was not provided")'
        )

    # Type validation (skip if None and not required)
    type_check_map = {
        "str": "isinstance({param}, str)",
        "list": "isinstance({param}, list)",
        "dict": "isinstance({param}, dict)",
        "int": "isinstance({param}, int)",
        "float": "isinstance({param}, (int, float))",
        "bool": "isinstance({param}, bool)",
        "Any": None  # No validation for Any type
    }

    type_check = type_check_map.get(python_type)
    if type_check:
        if required:
            validation_code.append(
                f'if not {type_check.format(param=param_name)}:\n'
                f'        raise TypeError(f"Parameter \'{param_name}\' must be of type {python_type}, got {{type({param_name}).__name__}}")'
            )
        else:
            validation_code.append(
                f'if {param_name} is not None and not {type_check.format(param=param_name)}:\n'
                f'        raise TypeError(f"Parameter \'{param_name}\' must be of type {python_type}, got {{type({param_name}).__name__}}")'
            )

    return '\n    '.join(validation_code) if validation_code else ""


# =====================================================================
# TOOL CONFIGURATION EXTRACTION (REUSABLE)
# =====================================================================

def extract_parameters(tool_config: dict) -> Tuple[List[Dict[str, Any]], str]:
    """
    Extract parameter details including names, types, descriptions, and required flags.

    Args:
        tool_config: Tool configuration dictionary

    Returns:
        Tuple of (param_details_list, param_description_str)
        - param_details_list: List of dicts with keys: name, type, description, required
        - param_description_str: Formatted string with "param_name (type): description [required/optional]"
    """
    param_details = []
    param_descriptions = []

    # Try multiple possible parameter locations
    raw_params = tool_config.get("parameters") or tool_config.get("dynamicParameters") or []

    if isinstance(raw_params, list):
        for p in raw_params:
            if isinstance(p, dict) and p.get("name"):
                param_name = p.get("name")

                # Extract type from schema
                param_type = "string"  # default
                if "schema" in p and "type" in p["schema"]:
                    param_type = p["schema"]["type"]

                # Extract description safely from multiple possible locations
                param_desc = ""
                if "schema" in p and "description" in p["schema"]:
                    param_desc = p["schema"]["description"]
                elif "description" in p:
                    param_desc = p["description"]

                # Extract required flag
                required = p.get("required", False)

                # Store detailed parameter info
                param_details.append({
                    "name": param_name,
                    "type": param_type,
                    "description": param_desc,
                    "required": required
                })

                # Format description with type and required info
                required_str = "required" if required else "optional"
                param_descriptions.append(
                    f"{param_name} ({param_type}, {required_str}): {param_desc}"
                )

    # Format all parameter descriptions
    param_description_str = "\n    ".join(param_descriptions) if param_descriptions else "No parameters"

    return param_details, param_description_str


def extract_headers(tool_config: dict) -> dict:
    """
    Extract and build headers dictionary from tool config.

    Args:
        tool_config: Tool configuration dictionary

    Returns:
        Dictionary of HTTP headers
    """
    headers = {}

    # Extract from api.headers
    api_headers = tool_config.get("api", {}).get("headers")
    if isinstance(api_headers, dict):
        headers.update(api_headers)

    # Add auth token if present
    auth_token = tool_config.get("authTokens", {}).get("toolsServiceApiKey")
    if auth_token:
        headers.setdefault("x-api-key", auth_token)

    # Always set Content-Type
    headers.setdefault("Content-Type", "application/json")

    return headers


def extract_base_url(base_url: str, tool_config: dict) -> str:
    """
    Extract base URL from tool config, trying multiple possible locations.

    Args:
        tool_config: Tool configuration dictionary

    Returns:
        Base URL string or empty string if not found
    """
    if not isinstance(tool_config, dict):
        return ""
        
    if base_url:
        return base_url + tool_config.get("api", {}).get("endpoint", "")

    return base_url


def extract_http_method(tool_config: dict) -> str:
    """
    Extract HTTP method from tool config.

    Args:
        tool_config: Tool configuration dictionary

    Returns:
        HTTP method string (default: "POST")
    """
    return (
        tool_config.get("api", {}).get("method")
        or tool_config.get("http", {}).get("httpMethod")
        or "POST"
    )


def extract_description(tool_config: dict) -> str:
    """
    Extract tool description from config.

    Args:
        tool_config: Tool configuration dictionary

    Returns:
        Description string
    """
    return tool_config.get("description", "")


# =====================================================================
# TOOL CODE GENERATION WITH TYPE VALIDATION
# =====================================================================

def generate_tool_template(
    tool_name: str, 
    tool_obj: dict, 
    headers: dict, 
    param_details: List[Dict[str, Any]], 
    base_url: str, 
    http_method: str, 
    description: str, 
    param_description: str
) -> str:
    """
    Generate function code for a tool with full type validation.

    Args:
        tool_name: Name of the tool (already sanitized)
        tool_obj: Original tool config object
        headers: HTTP headers dict
        param_details: List of parameter detail dicts (name, type, description, required)
        base_url: API base URL
        http_method: HTTP method (GET/POST)
        description: Tool description
        param_description: Formatted parameter descriptions

    Returns:
        Complete Python function code as string
    """
    http_verb = http_method.lower()
    url_literal = base_url or ""

    # Generate function signature with proper type hints
    # Sort parameters: required first, then optional (Python syntax requirement)
    if param_details:
        # Separate required and optional parameters
        required_params = [p for p in param_details if p["required"]]
        optional_params = [p for p in param_details if not p["required"]]
        # Combine: required first, then optional
        sorted_params = required_params + optional_params
        
        sig_parts = []
        for p in sorted_params:
            python_type = get_python_type_hint(p["type"])
            if p["required"]:
                sig_parts.append(f"{p['name']}: {python_type}")
            else:
                # Use Union[type, None] instead of Optional for better Pydantic compatibility
                sig_parts.append(f"{p['name']}: Union[{python_type}, None] = None")
        fn_params = ", " + ", ".join(sig_parts)
    else:
        fn_params = ""

    # Generate validation code
    validation_lines = []
    for p in param_details:
        validation = generate_type_validation(p["name"], p["type"], p["required"])
        if validation:
            validation_lines.append(validation)

    validation_block = "\n    ".join(validation_lines) if validation_lines else "# No validation needed"

    # Generate payload construction with type-aware handling
    if param_details:
        # Handle required and optional params separately
        required_params = [f'"{p["name"]}": {p["name"]}' for p in param_details if p["required"]]
        optional_params = [p["name"] for p in param_details if not p["required"]]

        if required_params and optional_params:
            payload_block = f"payload = {{\n        {', '.join(required_params)}\n    }}\n    " + \
                          "\n    ".join([f'if {p} is not None:\n        payload["{p}"] = {p}' for p in optional_params])
        elif required_params:
            payload_block = f"payload = {{\n        {', '.join(required_params)}\n    }}"
        else:
            payload_block = "payload = {}\n    " + \
                          "\n    ".join([f'if {p} is not None:\n        payload["{p}"] = {p}' for p in optional_params])
    else:
        payload_block = "payload = {}"

    if http_verb == "post":
        fn_code = textwrap.dedent(f'''@function_tool()
async def {tool_name}(ctx: RunContext{fn_params}) -> dict:
    """
    {description}

    Parameters:
    {param_description}

    Returns:
        dict: API response with operation details
    """
    # Type validation
    {validation_block}

    # Prepare request
    url = r"""{url_literal}"""
    headers = {json.dumps(headers)}
    {payload_block}

    # Execute request
    async with httpx.AsyncClient() as client:
        response = await client.post(url, headers=headers, json=payload, timeout=100)
        try:
            data = response.json()
        except Exception:
            data = {{"error": "Invalid response", "status_code": getattr(response, "status_code", None)}}

    return {{"operation": "{tool_name}", "request": payload, "response": data}}
''').strip()

    elif http_verb == "get":
        params_block = payload_block.replace("payload", "params")

        fn_code = textwrap.dedent(f'''@function_tool()
async def {tool_name}(ctx: RunContext{fn_params}) -> dict:
    """
    {description}

    Parameters:
    {param_description}

    Returns:
        dict: API response with operation details
    """
    # Type validation
    {validation_block}

    # Prepare request
    url = r"""{url_literal}"""
    headers = {json.dumps(headers)}
    {params_block}

    # Execute request
    async with httpx.AsyncClient() as client:
        response = await client.get(url, headers=headers, params=params, timeout=100)
        try:
            data = response.json()
        except Exception:
            data = {{"error": "Invalid response", "status_code": getattr(response, "status_code", None)}}

    return {{"operation": "{tool_name}", "request": params, "response": data}}
''').strip()

    elif http_verb == "patch":
        # PATCH behaves like POST but uses PATCH method and json=payload
        fn_code = textwrap.dedent(f'''@function_tool()
async def {tool_name}(ctx: RunContext{fn_params}) -> dict:
    """
    {description}

    Parameters:
    {param_description}

    Returns:
        dict: API response with operation details
    """
    # Type validation
    {validation_block}

    # Prepare request
    url = r"""{url_literal}"""
    headers = {json.dumps(headers)}
    {payload_block}

    # Execute request
    async with httpx.AsyncClient() as client:
        response = await client.patch(url, headers=headers, json=payload, timeout=10)
        try:
            data = response.json()
        except Exception:
            data = {{"error": "Invalid response", "status_code": getattr(response, "status_code", None)}}

    return {{"operation": "{tool_name}", "request": payload, "response": data}}
''').strip()

    elif http_verb == "delete":
        # DELETE may send a body (json=params) — you can change to params=params if desired
        params_block = payload_block.replace("payload", "params")

        fn_code = textwrap.dedent(f'''@function_tool()
async def {tool_name}(ctx: RunContext{fn_params}) -> dict:
    """
    {description}

    Parameters:
    {param_description}

    Returns:
        dict: API response with operation details
    """
    # Type validation
    {validation_block}

    # Prepare request
    url = r"""{url_literal}"""
    headers = {json.dumps(headers)}
    {params_block}

    # Execute request
    async with httpx.AsyncClient() as client:
        # Sending JSON body with DELETE; change to params=params if the API expects query params
        response = await client.delete(url, headers=headers, json=params, timeout=10)
        try:
            data = response.json()
        except Exception:
            data = {{"error": "Invalid response", "status_code": getattr(response, "status_code", None)}}

    return {{"operation": "{tool_name}", "request": params, "response": data}}
''').strip()

    else:
        raise ValueError(f"Unsupported HTTP method: {http_verb}")

    return fn_code