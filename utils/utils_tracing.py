"""
Tracing Utilities Module
========================
This module provides utilities for saving and visualizing LlamaIndex debug traces.

Key functionalities:
- Save LlamaDebug event traces to JSON files for future visualization
- Serialize CBEvent objects to JSON-compatible format
- Capture LLM inputs/outputs and event timing information
"""

import json
import os
import logging
from datetime import datetime
from typing import List, Any, Optional


def serialize_event(event: Any) -> dict:
    """
    Convert a single CBEvent to a JSON-serializable dictionary.
    
    Args:
        event: A CBEvent object from LlamaDebugHandler.
        
    Returns:
        dict: JSON-serializable representation of the event.
    """
    event_dict = {
        "event_id": getattr(event, 'id_', None),
        "event_type": str(getattr(event, 'event_type', None)),
        "time": str(getattr(event, 'time', None)),
        "payload": None,
    }
    
    # Handle payload serialization
    if hasattr(event, 'payload') and event.payload is not None:
        try:
            # Try to serialize payload directly
            payload = event.payload
            if isinstance(payload, dict):
                # Convert any non-serializable values to strings
                event_dict["payload"] = {
                    k: v if isinstance(v, (str, int, float, bool, list, dict, type(None))) else str(v)
                    for k, v in payload.items()
                }
            else:
                event_dict["payload"] = str(payload)
        except Exception as e:
            event_dict["payload"] = f"<serialization error: {str(e)}>"
    
    return event_dict


def serialize_events(events: List[Any]) -> List[dict]:
    """
    Convert a list of CBEvents to JSON-serializable format.
    
    Args:
        events: List of CBEvent objects from llama_debug.get_events().
        
    Returns:
        list: List of JSON-serializable event dictionaries.
    """
    return [serialize_event(event) for event in events]


def serialize_llm_inputs_outputs(llm_ios: List[Any]) -> List[dict]:
    """
    Convert LLM inputs/outputs to JSON-serializable format.
    
    Args:
        llm_ios: List of LLM input/output pairs from llama_debug.get_llm_inputs_outputs().
        
    Returns:
        list: List of JSON-serializable LLM I/O dictionaries.
    """
    serialized = []
    for item in llm_ios:
        try:
            io_dict = {
                "event_id": getattr(item, 'event_id', None),
                "messages": None,
                "output": None,
                "raw": str(item)
            }
            
            # Handle messages (inputs)
            if hasattr(item, 'messages') and item.messages is not None:
                messages = []
                for msg in item.messages:
                    if hasattr(msg, 'role') and hasattr(msg, 'content'):
                        messages.append({
                            "role": str(msg.role) if msg.role else "unknown",
                            "content": str(msg.content) if msg.content else ""
                        })
                    else:
                        messages.append(str(msg))
                io_dict["messages"] = messages
            
            # Handle output (response)
            if hasattr(item, 'output') and item.output is not None:
                output = item.output
                if hasattr(output, 'message'):
                    msg = output.message
                    io_dict["output"] = {
                        "role": str(getattr(msg, 'role', 'assistant')),
                        "content": str(getattr(msg, 'content', ''))
                    }
                else:
                    io_dict["output"] = str(output)
            
            serialized.append(io_dict)
        except Exception as e:
            serialized.append({
                "error": f"<serialization error: {str(e)}>",
                "raw": str(item)
            })
    
    return serialized


def serialize_event_time_info(time_info: Any) -> dict:
    """
    Convert event time info to JSON-serializable format.
    
    Args:
        time_info: EventStats from llama_debug.get_event_time_info().
        
    Returns:
        dict: JSON-serializable time info dictionary.
    """
    try:
        if time_info is None:
            return {"error": "No time info available"}
        
        # Convert EventStats to dict
        if hasattr(time_info, '__dict__'):
            result = {}
            for key, value in time_info.__dict__.items():
                if isinstance(value, dict):
                    # Handle nested dicts like event type stats
                    result[key] = {
                        str(k): float(v) if isinstance(v, (int, float)) else str(v)
                        for k, v in value.items()
                    }
                elif isinstance(value, (int, float)):
                    result[key] = float(value)
                else:
                    result[key] = str(value)
            return result
        else:
            return {"raw": str(time_info)}
    except Exception as e:
        return {"error": f"<serialization error: {str(e)}>"}


def save_trace_to_json(
    llama_debug,
    output_dir: str = "traces",
    filename_prefix: str = "my_trace",
    include_timestamp: bool = True
) -> str:
    """
    Save LlamaDebug event trace to a JSON file.
    
    Captures three types of trace data:
    1. get_events() - All callback events
    2. get_llm_inputs_outputs() - LLM prompts and responses
    3. get_event_time_info() - Timing statistics
    
    Args:
        llama_debug: LlamaDebugHandler instance with recorded events.
        output_dir: Directory to save the trace file. Defaults to "traces".
        filename_prefix: Prefix for the output filename. Defaults to "my_trace".
        include_timestamp: Whether to include timestamp in filename. Defaults to True.
        
    Returns:
        str: Path to the saved JSON file.
        
    Example:
        >>> from llama_index.core.callbacks import LlamaDebugHandler
        >>> from utils.utils_tracing import save_trace_to_json
        >>> 
        >>> llama_debug = LlamaDebugHandler(print_trace_on_end=True)
        >>> # ... run your LlamaIndex operations ...
        >>> trace_file = save_trace_to_json(llama_debug)
        >>> print(f"Trace saved to: {trace_file}")
    """
    # Create output directory if it doesn't exist
    os.makedirs(output_dir, exist_ok=True)
    
    # Get all events from the debug handler
    events = llama_debug.get_events()
    serialized_events = serialize_events(events)
    
    # Get LLM inputs/outputs
    try:
        llm_ios = llama_debug.get_llm_inputs_outputs()
        serialized_llm_ios = serialize_llm_inputs_outputs(llm_ios)
    except Exception as e:
        serialized_llm_ios = [{"error": f"Could not get LLM I/O: {str(e)}"}]
    
    # Get event time info
    try:
        time_info = llama_debug.get_event_time_info()
        serialized_time_info = serialize_event_time_info(time_info)
    except Exception as e:
        serialized_time_info = {"error": f"Could not get time info: {str(e)}"}
    
    # Build trace data with metadata and all three data types
    trace_data = {
        "metadata": {
            "created_at": datetime.now().isoformat(),
            "total_events": len(serialized_events),
            "total_llm_calls": len(serialized_llm_ios),
        },
        "events": serialized_events,
        "llm_inputs_outputs": serialized_llm_ios,
        "event_time_info": serialized_time_info
    }
    
    # Generate filename
    if include_timestamp:
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"{filename_prefix}_{timestamp}.json"
    else:
        filename = f"{filename_prefix}.json"
    
    output_path = os.path.join(output_dir, filename)
    
    # Save to JSON file
    with open(output_path, 'w', encoding='utf-8') as f:
        json.dump(trace_data, f, indent=2, default=str, ensure_ascii=False)
    
    logging.info(f"Trace saved to: {output_path}")
    return output_path


def load_trace_from_json(filepath: str) -> dict:
    """
    Load a previously saved trace from a JSON file.
    
    Args:
        filepath: Path to the JSON trace file.
        
    Returns:
        dict: Trace data containing metadata, events, llm_inputs_outputs, and event_time_info.
    """
    with open(filepath, 'r', encoding='utf-8') as f:
        return json.load(f)
