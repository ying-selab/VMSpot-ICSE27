import os
import json
import subprocess
import shutil
import re
from pathlib import Path
from typing import List, Dict, Any, Set, Tuple, Optional
import logging

# Tree-sitter imports
from tree_sitter import Language, Parser, Node
import tree_sitter_java as tsjava

# Import GUMTREE_BIN
from config import GUMTREE_BIN

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    datefmt='%H:%M:%S'
)
logger = logging.getLogger(__name__)

def _which(cmd):
    """Find the path of an executable file"""
    return shutil.which(cmd) or (cmd if Path(cmd).exists() else None)


class TreeSitterJavaParser:
    """Java parser using Tree-sitter"""

    def __init__(self):
        """Initialize Java language parser"""
        self.parser = Parser()

        # Get Java language C library object (returns pointer)
        java_lang_ptr = tsjava.language()

        # Language requires (ptr, name) two parameters
        java_language = Language(java_lang_ptr, 'java')
        self.parser.set_language(java_language)
        logger.info("TreeSitter Java Parser initialized successfully")
    
    def parse_java_symbols(self, file_path: str) -> Dict[str, Set[str]]:
        """
        Parse Java file and extract class, method, constructor, field, annotation, and import signatures
        Returns: {'classes': set(), 'methods': set(), 'fields': set(), 'annotations': set(), 'imports': set()}
        """
        symbols = {'classes': set(), 'methods': set(), 'fields': set(), 'annotations': set(), 'imports': set()}

        try:
            with open(file_path, 'rb') as f:  # Tree-sitter requires byte mode
                content = f.read()

            tree = self.parser.parse(content)
            root_node = tree.root_node

            # Extract classes, interfaces, enums, records
            self._extract_type_declarations(root_node, content, symbols)

            # Extract methods and constructors
            self._extract_methods(root_node, content, symbols)

            # Extract fields
            self._extract_fields(root_node, content, symbols)

            # Extract annotations
            self._extract_annotations(root_node, content, symbols)

            # Extract imports
            self._extract_imports(root_node, content, symbols)
            
            logger.info(f"Parsed {file_path}: {len(symbols['classes'])} classes, "
                       f"{len(symbols['methods'])} methods, {len(symbols['fields'])} fields, "
                       f"{len(symbols['annotations'])} annotations, {len(symbols['imports'])} imports")
            
        except FileNotFoundError:
            logger.error(f"File not found: {file_path}")
            return {'classes': set(), 'methods': set(), 'fields': set(), 'annotations': set(), 'imports': set()}
        except UnicodeDecodeError as e:
            logger.error(f"Encoding error in {file_path}: {e}")
            return {'classes': set(), 'methods': set(), 'fields': set(), 'annotations': set(), 'imports': set()}
        except Exception as e:
            logger.error(f"Failed to parse {file_path}: {type(e).__name__}: {e}")
            return {'classes': set(), 'methods': set(), 'fields': set(), 'annotations': set(), 'imports': set()}
        
        return symbols
    
    def _extract_type_declarations(self, node: Node, content: bytes, symbols: Dict[str, Set[str]]):
        """Extract type declarations (class, interface, enum, record)"""
        type_declaration_types = [
            'class_declaration',
            'interface_declaration', 
            'enum_declaration',
            'record_declaration',  # Java 14+ records
            'annotation_type_declaration'
        ]
        
        for type_node in self._find_nodes_by_types(node, type_declaration_types):
            name_node = self._find_child_by_type(type_node, 'identifier')
            if name_node:
                class_name = self._get_node_text(name_node, content)
                symbols['classes'].add(class_name)
                logger.debug(f"Found class: {class_name}")
    
    def _extract_methods(self, node: Node, content: bytes, symbols: Dict[str, Set[str]]):
        """Extract methods and constructors"""
        # Find all method declarations
        for method_node in self._find_nodes_by_type(node, 'method_declaration'):
            signature = self._extract_method_signature(method_node, content)
            if signature:
                symbols['methods'].add(signature)
                logger.debug(f"Found method: {signature}")

        # Find all constructors
        for ctor_node in self._find_nodes_by_type(node, 'constructor_declaration'):
            signature = self._extract_constructor_signature(ctor_node, content)
            if signature:
                symbols['methods'].add(signature)
                logger.debug(f"Found constructor: {signature}")

        # Handle compact constructors in records
        for compact_ctor in self._find_nodes_by_type(node, 'compact_constructor_declaration'):
            signature = self._extract_compact_constructor_signature(compact_ctor, content)
            if signature:
                symbols['methods'].add(signature)
                logger.debug(f"Found compact constructor: {signature}")
    
    def _extract_fields(self, node: Node, content: bytes, symbols: Dict[str, Set[str]]):
        """Extract fields (attributes)"""
        # Find all field declarations
        for field_node in self._find_nodes_by_type(node, 'field_declaration'):
            field_signatures = self._extract_field_signatures(field_node, content)
            for sig in field_signatures:
                symbols['fields'].add(sig)
                logger.debug(f"Found field: {sig}")

        # Handle enum constants (also considered as fields)
        for enum_constant in self._find_nodes_by_type(node, 'enum_constant'):
            field_sig = self._extract_enum_constant_signature(enum_constant, content)
            if field_sig:
                symbols['fields'].add(field_sig)
                logger.debug(f"Found enum constant: {field_sig}")
    
    def _extract_annotations(self, node: Node, content: bytes, symbols: Dict[str, Set[str]]):
        """Extract annotation usage (not annotation definitions)"""
        # Find all annotation nodes
        for annotation_node in self._find_nodes_by_type(node, 'marker_annotation'):
            annotation_sig = self._extract_annotation_signature(annotation_node, content)
            if annotation_sig:
                symbols['annotations'].add(annotation_sig)
                logger.debug(f"Found annotation: {annotation_sig}")

        # Handle annotations with parameters
        for annotation_node in self._find_nodes_by_type(node, 'annotation'):
            annotation_sig = self._extract_annotation_signature(annotation_node, content)
            if annotation_sig:
                symbols['annotations'].add(annotation_sig)
                logger.debug(f"Found annotation: {annotation_sig}")

    def _extract_imports(self, node: Node, content: bytes, symbols: Dict[str, Set[str]]):
        """Extract import statements"""
        for import_node in self._find_nodes_by_type(node, 'import_declaration'):
            import_path_node = self._find_child_by_type(import_node, 'scoped_identifier')
            if not import_path_node:
                import_path_node = self._find_child_by_type(import_node, 'identifier')

            if import_path_node:
                import_path = self._get_node_text(import_path_node, content)

                # Check if it's a wildcard import
                if self._find_child_by_type(import_node, 'asterisk'):
                    import_path += ".*"

                symbols['imports'].add(import_path)
                logger.debug(f"Found import: {import_path}")
    
    def _extract_field_signatures(self, field_node: Node, content: bytes) -> List[str]:
        """
        Extract field signature list (one declaration may contain multiple fields)
        Format: ClassName.fieldName
        """
        signatures = []

        try:
            # Get parent class name
            class_name = self._find_parent_class_name(field_node, content)

            # Find variable declarators (may have multiple)
            # e.g.: private int x, y, z; will have 3 variable_declarators
            declarators = self._find_nodes_by_type(field_node, 'variable_declarator')

            for declarator in declarators:
                # Get field name
                name_node = self._find_child_by_type(declarator, 'identifier')
                if name_node:
                    field_name = self._get_node_text(name_node, content)
                    signature = f"{class_name}.{field_name}"
                    signatures.append(signature)

        except Exception as e:
            logger.warning(f"Failed to extract field signature: {e}")

        return signatures
    
    def _extract_enum_constant_signature(self, enum_constant_node: Node, content: bytes) -> Optional[str]:
        """
        Extract enum constant signature
        Format: ClassName.CONSTANT_NAME
        """
        try:
            # Get parent enum class name
            class_name = self._find_parent_class_name(enum_constant_node, content)

            # Get enum constant name
            name_node = self._find_child_by_type(enum_constant_node, 'identifier')
            if name_node:
                constant_name = self._get_node_text(name_node, content)
                return f"{class_name}.{constant_name}"

        except Exception as e:
            logger.warning(f"Failed to extract enum constant signature: {e}")

        return None
    
    def _extract_annotation_signature(self, annotation_node: Node, content: bytes) -> Optional[str]:
        """
        Extract annotation signature
        Format: ClassName.@AnnotationName
        """
        try:
            # Get class name where annotation is located
            class_name = self._find_parent_class_name(annotation_node, content)

            # Get annotation name
            # Annotation name may be identifier or scoped_identifier (e.g., @javax.annotation.Nullable)
            name_node = self._find_child_by_type(annotation_node, 'identifier')
            if not name_node:
                name_node = self._find_child_by_type(annotation_node, 'scoped_identifier')

            if name_node:
                annotation_name = self._get_node_text(name_node, content)
                # Keep only the simple name (remove package name)
                simple_name = annotation_name.split('.')[-1]
                return f"{class_name}.@{simple_name}"

        except Exception as e:
            logger.warning(f"Failed to extract annotation signature: {e}")

        return None
    
    def _extract_method_signature(self, method_node: Node, content: bytes) -> Optional[str]:
        """Extract method signature"""
        try:
            # Get method name
            name_node = self._find_child_by_type(method_node, 'identifier')
            if not name_node:
                return None
            method_name = self._get_node_text(name_node, content)

            # Get parent class name
            class_name = self._find_parent_class_name(method_node, content)

            # Get parameter types
            param_types = self._extract_parameter_types(method_node, content)

            signature = f"{class_name}.{method_name}({','.join(param_types)})"
            return signature

        except Exception as e:
            logger.warning(f"Failed to extract method signature: {e}")
            return None
    
    def _extract_constructor_signature(self, ctor_node: Node, content: bytes) -> Optional[str]:
        """Extract constructor signature"""
        try:
            # Constructor name is the class name
            name_node = self._find_child_by_type(ctor_node, 'identifier')
            if not name_node:
                return None
            constructor_name = self._get_node_text(name_node, content)

            # Get parent class name
            class_name = self._find_parent_class_name(ctor_node, content)

            # Get parameter types
            param_types = self._extract_parameter_types(ctor_node, content)

            signature = f"{class_name}.{constructor_name}({','.join(param_types)})"
            return signature

        except Exception as e:
            logger.warning(f"Failed to extract constructor signature: {e}")
            return None
    
    def _extract_compact_constructor_signature(self, ctor_node: Node, content: bytes) -> Optional[str]:
        """Extract record compact constructor signature"""
        try:
            class_name = self._find_parent_class_name(ctor_node, content)

            # For compact constructors, parameters are obtained from parent record's parameter list
            parent_record = ctor_node.parent
            while parent_record and parent_record.type != 'record_declaration':
                parent_record = parent_record.parent

            if parent_record:
                param_types = self._extract_parameter_types(parent_record, content)
                return f"{class_name}.{class_name}({','.join(param_types)})"

            return f"{class_name}.{class_name}()"

        except Exception as e:
            logger.warning(f"Failed to extract compact constructor signature: {e}")
            return None
    
    def _extract_parameter_types(self, node: Node, content: bytes) -> List[str]:
        """Extract parameter type list"""
        param_types = []

        # Find formal_parameters node
        params_node = self._find_child_by_type(node, 'formal_parameters')
        if not params_node:
            return param_types

        # Iterate through each parameter
        for param in self._find_children_by_type(params_node, 'formal_parameter'):
            param_type = self._extract_parameter_type(param, content)
            if param_type:
                param_types.append(param_type)

        # Handle spread_parameter (varargs)
        for param in self._find_children_by_type(params_node, 'spread_parameter'):
            param_type = self._extract_parameter_type(param, content)
            if param_type:
                param_types.append(param_type + "...")

        return param_types
    
    def _extract_parameter_type(self, param_node: Node, content: bytes) -> Optional[str]:
        """Extract type of a single parameter"""
        # Find type node (may be various types)
        type_nodes = [
            'type_identifier',
            'integral_type',
            'floating_point_type',
            'boolean_type',
            'generic_type',
            'array_type',
            'scoped_type_identifier',
            'void_type'
        ]
        
        for child in param_node.children:
            if child.type in type_nodes:
                return self._get_node_text(child, content)
            # Recursively find nested types
            if 'type' in child.type:
                type_text = self._get_node_text(child, content)
                if type_text and type_text not in ['final', 'var']:
                    return type_text

        return "?"
    
    def _find_parent_class_name(self, node: Node, content: bytes) -> str:
        """Find the class name that the node belongs to"""
        class_names = []
        current = node.parent

        while current:
            if current.type in ['class_declaration', 'interface_declaration',
                               'enum_declaration', 'record_declaration',
                               'annotation_type_declaration']:
                name_node = self._find_child_by_type(current, 'identifier')
                if name_node:
                    class_name = self._get_node_text(name_node, content)
                    class_names.insert(0, class_name)
            current = current.parent

        if class_names:
            return '$'.join(class_names)
        return "Unknown"
    
    def _find_child_by_type(self, node: Node, node_type: str) -> Optional[Node]:
        """Find the first child node of specified type"""
        for child in node.children:
            if child.type == node_type:
                return child
        return None

    def _find_children_by_type(self, node: Node, node_type: str) -> List[Node]:
        """Find all child nodes of specified type"""
        return [child for child in node.children if child.type == node_type]

    def _find_nodes_by_type(self, node: Node, node_type: str) -> List[Node]:
        """Recursively find all nodes of specified type"""
        results = []

        if node.type == node_type:
            results.append(node)

        for child in node.children:
            results.extend(self._find_nodes_by_type(child, node_type))

        return results

    def _find_nodes_by_types(self, node: Node, node_types: List[str]) -> List[Node]:
        """Recursively find all nodes matching specified type list"""
        results = []

        if node.type in node_types:
            results.append(node)

        for child in node.children:
            results.extend(self._find_nodes_by_types(child, node_types))

        return results

    def _get_node_text(self, node: Node, content: bytes) -> str:
        """Get text content of the node"""
        return content[node.start_byte:node.end_byte].decode('utf-8', errors='ignore')
    
    def _extract_node_with_comments(self, node: Node, content: bytes) -> str:
        """
        Extract complete code of the node, including preceding comments (Javadoc/annotations)
        """
        # Find all comments and annotations before the node
        start_byte = node.start_byte

        # Search sibling nodes backwards, collect comments and annotations
        current = node.prev_sibling
        comment_nodes = []

        while current:
            if current.type in ['line_comment', 'block_comment', 'marker_annotation', 'annotation']:
                comment_nodes.insert(0, current)
                start_byte = current.start_byte
                current = current.prev_sibling
            elif current.type == 'modifiers':
                # Modifier nodes may contain annotations
                for child in current.children:
                    if child.type in ['marker_annotation', 'annotation']:
                        comment_nodes.insert(0, child)
                        start_byte = min(start_byte, child.start_byte)
                break
            else:
                break

        # Extract complete code from first comment/annotation to node end
        end_byte = node.end_byte
        full_code = content[start_byte:end_byte].decode('utf-8', errors='ignore')

        return full_code.strip()
    
    def _extract_method_full_code(self, method_node: Node, content: bytes) -> str:
        """Extract complete code of method (including comments and annotations)"""
        return self._extract_node_with_comments(method_node, content)

    def _extract_field_full_code(self, field_node: Node, content: bytes) -> str:
        """Extract complete code of field (including comments and annotations)"""
        return self._extract_node_with_comments(field_node, content)

    def _extract_annotation_full_code(self, annotation_node: Node, content: bytes) -> str:
        """Extract complete code of annotation"""
        return self._get_node_text(annotation_node, content)
    
    def build_method_location_map(self, file_path: str) -> Dict[str, Dict[str, Any]]:
        """
        Build method signature -> detailed info mapping
        Returns: {
            "signature": {
                "start_pos": int,
                "end_pos": int,
                "full_code": str,  # Complete code including comments and annotations
                "node_type": str
            }
        }
        """
        location_map = {}

        try:
            with open(file_path, 'rb') as f:
                content = f.read()

            tree = self.parser.parse(content)
            root_node = tree.root_node

            # Process regular methods
            for method_node in self._find_nodes_by_type(root_node, 'method_declaration'):
                signature = self._extract_method_signature(method_node, content)
                if signature:
                    full_code = self._extract_method_full_code(method_node, content)
                    location_map[signature] = {
                        "start_pos": method_node.start_byte,
                        "end_pos": method_node.end_byte,
                        "full_code": full_code,
                        "node_type": "method_declaration"
                    }

            # Process constructors
            for ctor_node in self._find_nodes_by_type(root_node, 'constructor_declaration'):
                signature = self._extract_constructor_signature(ctor_node, content)
                if signature:
                    full_code = self._extract_method_full_code(ctor_node, content)
                    location_map[signature] = {
                        "start_pos": ctor_node.start_byte,
                        "end_pos": ctor_node.end_byte,
                        "full_code": full_code,
                        "node_type": "constructor_declaration"
                    }

            # Process compact constructors
            for compact_ctor in self._find_nodes_by_type(root_node, 'compact_constructor_declaration'):
                signature = self._extract_compact_constructor_signature(compact_ctor, content)
                if signature:
                    full_code = self._extract_method_full_code(compact_ctor, content)
                    location_map[signature] = {
                        "start_pos": compact_ctor.start_byte,
                        "end_pos": compact_ctor.end_byte,
                        "full_code": full_code,
                        "node_type": "compact_constructor_declaration"
                    }
            
            logger.debug(f"Built location map with {len(location_map)} entries for {file_path}")
            
        except Exception as e:
            logger.error(f"Failed to build location map for {file_path}: {e}")
        
        return location_map
    
    def build_field_location_map(self, file_path: str) -> Dict[str, Dict[str, Any]]:
        """
        Build field signature -> detailed info mapping
        Returns: {
            "signature": {
                "start_pos": int,
                "end_pos": int,
                "full_code": str,  # Complete declaration including comments and annotations
                "node_type": str
            }
        }
        """
        location_map = {}

        try:
            with open(file_path, 'rb') as f:
                content = f.read()

            tree = self.parser.parse(content)
            root_node = tree.root_node

            # Process field declarations
            for field_node in self._find_nodes_by_type(root_node, 'field_declaration'):
                declarators = self._find_nodes_by_type(field_node, 'variable_declarator')
                full_code = self._extract_field_full_code(field_node, content)
                
                for declarator in declarators:
                    class_name = self._find_parent_class_name(field_node, content)
                    name_node = self._find_child_by_type(declarator, 'identifier')
                    if name_node:
                        field_name = self._get_node_text(name_node, content)
                        signature = f"{class_name}.{field_name}"
                        # Use the position of the entire field_declaration
                        location_map[signature] = {
                            "start_pos": field_node.start_byte,
                            "end_pos": field_node.end_byte,
                            "full_code": full_code,
                            "node_type": "field_declaration"
                        }

            # Process enum constants
            for enum_constant in self._find_nodes_by_type(root_node, 'enum_constant'):
                signature = self._extract_enum_constant_signature(enum_constant, content)
                if signature:
                    full_code = self._extract_node_with_comments(enum_constant, content)
                    location_map[signature] = {
                        "start_pos": enum_constant.start_byte,
                        "end_pos": enum_constant.end_byte,
                        "full_code": full_code,
                        "node_type": "enum_constant"
                    }
            
            logger.debug(f"Built field location map with {len(location_map)} entries for {file_path}")
            
        except Exception as e:
            logger.error(f"Failed to build field location map for {file_path}: {e}")
        
        return location_map
    
    def build_annotation_location_map(self, file_path: str) -> Dict[str, Dict[str, Any]]:
        """
        Build annotation signature -> detailed info mapping
        Returns: {
            "signature": {
                "start_pos": int,
                "end_pos": int,
                "full_code": str,
                "node_type": str
            }
        }
        """
        location_map = {}

        try:
            with open(file_path, 'rb') as f:
                content = f.read()

            tree = self.parser.parse(content)
            root_node = tree.root_node

            # Process marker_annotation
            for annotation_node in self._find_nodes_by_type(root_node, 'marker_annotation'):
                signature = self._extract_annotation_signature(annotation_node, content)
                if signature:
                    full_code = self._extract_annotation_full_code(annotation_node, content)
                    location_map[signature] = {
                        "start_pos": annotation_node.start_byte,
                        "end_pos": annotation_node.end_byte,
                        "full_code": full_code,
                        "node_type": "marker_annotation"
                    }

            # Process annotations with parameters
            for annotation_node in self._find_nodes_by_type(root_node, 'annotation'):
                signature = self._extract_annotation_signature(annotation_node, content)
                if signature:
                    full_code = self._extract_annotation_full_code(annotation_node, content)
                    location_map[signature] = {
                        "start_pos": annotation_node.start_byte,
                        "end_pos": annotation_node.end_byte,
                        "full_code": full_code,
                        "node_type": "annotation"
                    }
            
            logger.debug(f"Built annotation location map with {len(location_map)} entries for {file_path}")
            
        except Exception as e:
            logger.error(f"Failed to build annotation location map for {file_path}: {e}")
        
        return location_map


# Global parser instance (avoid repeated initialization)
_parser_instance = None

def _get_parser() -> TreeSitterJavaParser:
    """Get global parser instance"""
    global _parser_instance
    if _parser_instance is None:
        try:
            _parser_instance = TreeSitterJavaParser()
        except Exception as e:
            logger.error(f"Failed to initialize TreeSitterJavaParser: {e}")
            logger.error("Please ensure tree-sitter and tree-sitter-java are installed correctly:")
            logger.error("  pip install tree-sitter==0.21.3 tree-sitter-java==0.21.0")
            raise
    return _parser_instance


def _parse_java_symbols(file_path: str) -> Dict[str, Set[str]]:
    """
    Parse Java file, extract class, method, constructor, field, annotation, and import signatures
    Returns: {'classes': set(), 'methods': set(), 'fields': set(), 'annotations': set(), 'imports': set()}
    """
    parser = _get_parser()
    return parser.parse_java_symbols(file_path)


def _build_method_location_map(file_path: str) -> Dict[str, Dict[str, Any]]:
    """
    Use Tree-sitter to scan Java file, build "Signature" -> detailed info map.
    (Includes methods and constructors)
    """
    parser = _get_parser()
    return parser.build_method_location_map(file_path)


def _build_field_location_map(file_path: str) -> Dict[str, Dict[str, Any]]:
    """
    Build field signature -> detailed info mapping
    """
    parser = _get_parser()
    return parser.build_field_location_map(file_path)


def _build_annotation_location_map(file_path: str) -> Dict[str, Dict[str, Any]]:
    """
    Build annotation signature -> detailed info mapping
    """
    parser = _get_parser()
    return parser.build_annotation_location_map(file_path)


def _parse_gumtree_diff(diff_json: Dict[str, Any], before_file: str, after_file: str,
                       before_symbols: Dict[str, Set[str]]) -> Dict[str, Set[str]]:
    """
    Parse GumTree JSON, combine before and after file info to map back to method, field, and annotation signatures
    Returns: {'methods': set(), 'fields': set(), 'annotations': set(), 'imports': set()}
    """
    changed_symbols = {'methods': set(), 'fields': set(), 'annotations': set(), 'imports': set()}
    change_locations_in_before = []
    insert_locations_in_after = []

    # 1. Extract two sets of change locations from GumTree JSON
    try:
        actions = diff_json.get('actions', [])
        for action in actions:
            action_type = action.get('action')
            pos_to_add = -1
            is_insert_action = False

            # Handle operations pointing to before_file
            if action_type in ['delete-tree', 'delete-node', 'update-node', 'move-tree']:
                node_obj = action.get('node')
                tree_str = action.get('tree')
                if isinstance(node_obj, dict) and 'pos' in node_obj:
                    pos_to_add = int(node_obj['pos'])
                elif isinstance(tree_str, str):
                    match = re.search(r'\[(\d+),\d+\]', tree_str)
                    pos_to_add = int(match.group(1)) if match else -1
                elif action_type == 'move-tree' and isinstance(node_obj, int) and isinstance(tree_str, str):
                    match = re.search(r'\[(\d+),\d+\]', tree_str)
                    pos_to_add = int(match.group(1)) if match else -1

            # Handle insert operations pointing to after_file
            elif action_type in ['insert-tree', 'insert-node']:
                is_insert_action = True
                node_obj = action.get('node')
                tree_str = action.get('tree')
                if isinstance(node_obj, dict) and 'pos' in node_obj:
                    pos_to_add = int(node_obj['pos'])
                elif isinstance(tree_str, str):
                    match = re.search(r'\[(\d+),\d+\]', tree_str)
                    pos_to_add = int(match.group(1)) if match else -1

            # Add to corresponding list
            if pos_to_add >= 0:
                if is_insert_action:
                    insert_locations_in_after.append(pos_to_add)
                else:
                    change_locations_in_before.append(pos_to_add)

    except Exception as e:
        logger.warning(f"Failed to parse GumTree diff JSON: {e}")
        return changed_symbols

    if not change_locations_in_before and not insert_locations_in_after:
        return changed_symbols

    # 2. Build position maps for before and after (now returns dictionaries)
    methods_map_before = {}
    fields_map_before = {}
    annotations_map_before = {}

    if change_locations_in_before:
        methods_map_before = _build_method_location_map(before_file)
        fields_map_before = _build_field_location_map(before_file)
        annotations_map_before = _build_annotation_location_map(before_file)

    methods_map_after = {}
    fields_map_after = {}
    annotations_map_after = {}

    if insert_locations_in_after:
        methods_map_after = _build_method_location_map(after_file)
        fields_map_after = _build_field_location_map(after_file)
        annotations_map_after = _build_annotation_location_map(after_file)

    # 3. Use before_locations to check methods, fields, and annotations
    for signature, info in methods_map_before.items():
        start, end = info['start_pos'], info['end_pos']
        for loc in change_locations_in_before:
            if start <= loc <= end:
                changed_symbols['methods'].add(signature)
                break
    
    for signature, info in fields_map_before.items():
        start, end = info['start_pos'], info['end_pos']
        for loc in change_locations_in_before:
            if start <= loc <= end:
                changed_symbols['fields'].add(signature)
                break
    
    for signature, info in annotations_map_before.items():
        start, end = info['start_pos'], info['end_pos']
        for loc in change_locations_in_before:
            if start <= loc <= end:
                changed_symbols['annotations'].add(signature)
                break

    # 4. Use after_locations to check methods, fields, and annotations
    for signature, info in methods_map_after.items():
        if signature in changed_symbols['methods']:
            continue
        if signature in before_symbols.get('methods', set()):
            start, end = info['start_pos'], info['end_pos']
            for loc in insert_locations_in_after:
                if start <= loc <= end:
                    changed_symbols['methods'].add(signature)
                    break
    
    for signature, info in fields_map_after.items():
        if signature in changed_symbols['fields']:
            continue
        if signature in before_symbols.get('fields', set()):
            start, end = info['start_pos'], info['end_pos']
            for loc in insert_locations_in_after:
                if start <= loc <= end:
                    changed_symbols['fields'].add(signature)
                    break
    
    for signature, info in annotations_map_after.items():
        if signature in changed_symbols['annotations']:
            continue
        if signature in before_symbols.get('annotations', set()):
            start, end = info['start_pos'], info['end_pos']
            for loc in insert_locations_in_after:
                if start <= loc <= end:
                    changed_symbols['annotations'].add(signature)
                    break

    return changed_symbols


def _get_changed_files_from_git(repo_path: str, before_sha: str, after_sha: str) -> List[Dict[str, str]]:
    """Get list of changed files using git diff"""
    cmd = ["git", "-C", repo_path, "diff", "--name-status", before_sha, after_sha]
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, check=True)
        changed_files = []
        for line in p.stdout.strip().split('\n'):
            if not line:
                continue
            parts = line.split('\t')
            if len(parts) < 2:
                continue
            if len(parts) == 3:
                status, old_path, file_path = parts[0], parts[1], parts[2]
            else:
                status, file_path = parts[0], parts[1]
            if file_path.endswith(".java"):
                changed_files.append({"status": status, "path": file_path})
        return changed_files
    except subprocess.CalledProcessError as e:
        raise RuntimeError(f"Git diff failed: {e.stderr}") from e


def diff_with_gumtree_dir(before_dir: str, after_dir: str, changed_files: List[Dict[str, str]]) -> List[Dict[str, Any]]:
    """
    Use GumTree for method-level difference detection (including methods, fields, and annotations)
    """
    results = []
    gum = _which(GUMTREE_BIN)
    if not gum:
        raise FileNotFoundError("gumtree not found. Set GUMTREE_BIN or put it on PATH.")

    for file_info in changed_files:
        status, rel_path = file_info["status"], file_info["path"]
        before_file = os.path.join(before_dir, rel_path)
        after_file = os.path.join(after_dir, rel_path)

        # Ensure file exists
        if (not os.path.exists(after_file) and status.startswith('A')) or \
           (not os.path.exists(before_file) and status.startswith('D')) or \
           ((status.startswith('M') or status.startswith('R')) and \
            (not os.path.exists(before_file) or not os.path.exists(after_file))):
            continue

        if status.startswith('A'):
            # Added file - get complete code
            after_symbols = _parse_java_symbols(after_file)
            methods_map = _build_method_location_map(after_file)
            fields_map = _build_field_location_map(after_file)
            annotations_map = _build_annotation_location_map(after_file)
            
            for class_name in after_symbols['classes']:
                results.append({
                    "path": after_file,
                    "symbol": class_name,
                    "kind": "class",
                    "change_type": "added",
                    "description": f"class {class_name} added",
                    "source": "tree-sitter"
                })
            
            for method_sig in after_symbols['methods']:
                full_code = methods_map.get(method_sig, {}).get('full_code', '')
                results.append({
                    "path": after_file,
                    "symbol": method_sig,
                    "kind": "method",
                    "change_type": "added",
                    "description": full_code,  # Complete method code (including comments and annotations)
                    "source": "tree-sitter"
                })
            
            for field_sig in after_symbols['fields']:
                full_code = fields_map.get(field_sig, {}).get('full_code', '')
                results.append({
                    "path": after_file,
                    "symbol": field_sig,
                    "kind": "field",
                    "change_type": "added",
                    "description": full_code,  # Complete field declaration (including comments and annotations)
                    "source": "tree-sitter"
                })
            
            for annotation_sig in after_symbols['annotations']:
                full_code = annotations_map.get(annotation_sig, {}).get('full_code', '')
                results.append({
                    "path": after_file,
                    "symbol": annotation_sig,
                    "kind": "annotation",
                    "change_type": "added",
                    "description": full_code,  # Complete annotation
                    "source": "tree-sitter"
                })
            
            for import_sig in after_symbols.get('imports', set()):
                results.append({
                    "path": after_file,
                    "symbol": import_sig,
                    "kind": "import",
                    "change_type": "added",
                    "description": f"import {import_sig}",
                    "source": "tree-sitter"
                })

        elif status.startswith('D'):
            # Deleted file
            before_symbols = _parse_java_symbols(before_file)
            methods_map = _build_method_location_map(before_file)
            fields_map = _build_field_location_map(before_file)
            annotations_map = _build_annotation_location_map(before_file)
            
            for class_name in before_symbols['classes']:
                results.append({
                    "path": before_file,
                    "symbol": class_name,
                    "kind": "class",
                    "change_type": "removed",
                    "description": f"class {class_name} removed (file deleted)",
                    "source": "tree-sitter"
                })
            
            for method_sig in before_symbols['methods']:
                full_code = methods_map.get(method_sig, {}).get('full_code', '')
                results.append({
                    "path": before_file,
                    "symbol": method_sig,
                    "kind": "method",
                    "change_type": "removed",
                    "description": full_code,
                    "source": "tree-sitter"
                })
            
            for field_sig in before_symbols['fields']:
                full_code = fields_map.get(field_sig, {}).get('full_code', '')
                results.append({
                    "path": before_file,
                    "symbol": field_sig,
                    "kind": "field",
                    "change_type": "removed",
                    "description": full_code,
                    "source": "tree-sitter"
                })
            
            for annotation_sig in before_symbols['annotations']:
                full_code = annotations_map.get(annotation_sig, {}).get('full_code', '')
                results.append({
                    "path": before_file,
                    "symbol": annotation_sig,
                    "kind": "annotation",
                    "change_type": "removed",
                    "description": full_code,
                    "source": "tree-sitter"
                })

            for import_sig in before_symbols.get('imports', set()):
                results.append({
                    "path": before_file,
                    "symbol": import_sig,
                    "kind": "import",
                    "change_type": "removed",
                    "description": f"import {import_sig}",
                    "source": "tree-sitter"
                })

        elif status.startswith('M') or status.startswith('R'):
            # Modified or renamed file
            file_results = []
            before_symbols = _parse_java_symbols(before_file)
            after_symbols = _parse_java_symbols(after_file)
            
            # Get position mappings
            before_methods_map = _build_method_location_map(before_file)
            after_methods_map = _build_method_location_map(after_file)
            before_fields_map = _build_field_location_map(before_file)
            after_fields_map = _build_field_location_map(after_file)
            before_annotations_map = _build_annotation_location_map(before_file)
            after_annotations_map = _build_annotation_location_map(after_file)

            # Tree-sitter set operations to detect signature changes
            added_methods = after_symbols['methods'] - before_symbols['methods']
            deleted_methods = before_symbols['methods'] - after_symbols['methods']
            added_fields = after_symbols['fields'] - before_symbols['fields']
            deleted_fields = before_symbols['fields'] - after_symbols['fields']
            added_annotations = after_symbols['annotations'] - before_symbols['annotations']
            deleted_annotations = before_symbols['annotations'] - after_symbols['annotations']
            added_imports = after_symbols.get('imports', set()) - before_symbols.get('imports', set())
            deleted_imports = before_symbols.get('imports', set()) - after_symbols.get('imports', set())

            # Method changes
            for method_sig in added_methods:
                full_code = after_methods_map.get(method_sig, {}).get('full_code', '')
                file_results.append({
                    "path": after_file,
                    "symbol": method_sig,
                    "kind": "method",
                    "change_type": "added",
                    "description": full_code,
                    "source": "tree-sitter"
                })
            
            for method_sig in deleted_methods:
                full_code = before_methods_map.get(method_sig, {}).get('full_code', '')
                file_results.append({
                    "path": before_file,
                    "symbol": method_sig,
                    "kind": "method",
                    "change_type": "removed",
                    "description": full_code,
                    "source": "tree-sitter"
                })

            # Field changes
            for field_sig in added_fields:
                full_code = after_fields_map.get(field_sig, {}).get('full_code', '')
                file_results.append({
                    "path": after_file,
                    "symbol": field_sig,
                    "kind": "field",
                    "change_type": "added",
                    "description": full_code,
                    "source": "tree-sitter"
                })
            
            for field_sig in deleted_fields:
                full_code = before_fields_map.get(field_sig, {}).get('full_code', '')
                file_results.append({
                    "path": before_file,
                    "symbol": field_sig,
                    "kind": "field",
                    "change_type": "removed",
                    "description": full_code,
                    "source": "tree-sitter"
                })

            # Annotation changes
            for annotation_sig in added_annotations:
                full_code = after_annotations_map.get(annotation_sig, {}).get('full_code', '')
                file_results.append({
                    "path": after_file,
                    "symbol": annotation_sig,
                    "kind": "annotation",
                    "change_type": "added",
                    "description": full_code,
                    "source": "tree-sitter"
                })
            
            for annotation_sig in deleted_annotations:
                full_code = before_annotations_map.get(annotation_sig, {}).get('full_code', '')
                file_results.append({
                    "path": before_file,
                    "symbol": annotation_sig,
                    "kind": "annotation",
                    "change_type": "removed",
                    "description": full_code,
                    "source": "tree-sitter"
                })

            # Import changes
            for import_sig in added_imports:
                file_results.append({
                    "path": after_file,
                    "symbol": import_sig,
                    "kind": "import",
                    "change_type": "added",
                    "description": f"import {import_sig}",
                    "source": "tree-sitter"
                })

            for import_sig in deleted_imports:
                file_results.append({
                    "path": before_file,
                    "symbol": import_sig,
                    "kind": "import",
                    "change_type": "removed",
                    "description": f"import {import_sig}",
                    "source": "tree-sitter"
                })

            # GumTree detects internal modifications in method bodies, fields, and annotations
            try:
                cmd = [gum, "textdiff", "-f", "json", before_file, after_file]
                p = subprocess.run(cmd, capture_output=True, text=True, timeout=60, 
                                 encoding='utf-8', errors='ignore')

                if not p.stdout or p.stdout.strip() == "":
                    diff_data = {"actions": []}
                else:
                    diff_data = json.loads(p.stdout)

                modified_symbols = _parse_gumtree_diff(diff_data, before_file, after_file, before_symbols)

                # Process modified methods
                for method_sig in modified_symbols['methods']:
                    if method_sig in before_symbols['methods'] and method_sig in after_symbols['methods']:
                        before_full_code = before_methods_map.get(method_sig, {}).get('full_code', '')
                        after_full_code = after_methods_map.get(method_sig, {}).get('full_code', '')
                        file_results.append({
                            "before_path": before_file,
                            "after_path": after_file,
                            "symbol": method_sig,
                            "kind": "method",
                            "change_type": "modified",
                            "before_fix": before_full_code,
                            "after_fix": after_full_code,
                            "source": "tree-sitter+gumtree"
                        })

                # Process modified fields
                for field_sig in modified_symbols['fields']:
                    if field_sig in before_symbols['fields'] and field_sig in after_symbols['fields']:
                        before_full_code = before_fields_map.get(field_sig, {}).get('full_code', '')
                        after_full_code = after_fields_map.get(field_sig, {}).get('full_code', '')
                        file_results.append({
                            "before_path": before_file,
                            "after_path": after_file,
                            "symbol": field_sig,
                            "kind": "field",
                            "change_type": "modified",
                            "before_fix": before_full_code,
                            "after_fix": after_full_code,
                            "source": "tree-sitter+gumtree"
                        })

                # Process modified annotations
                for annotation_sig in modified_symbols['annotations']:
                    if annotation_sig in before_symbols['annotations'] and annotation_sig in after_symbols['annotations']:
                        before_full_code = before_annotations_map.get(annotation_sig, {}).get('full_code', '')
                        after_full_code = after_annotations_map.get(annotation_sig, {}).get('full_code', '')
                        file_results.append({
                            "before_path": before_file,
                            "after_path": after_file,
                            "symbol": annotation_sig,
                            "kind": "annotation",
                            "change_type": "modified",
                            "before_fix": before_full_code,
                            "after_fix": after_full_code,
                            "source": "tree-sitter+gumtree"
                        })
                
            except subprocess.TimeoutExpired:
                logger.error(f"GumTree timeout for {rel_path}, using fallback")
                # Fallback strategy: mark all common symbols as possibly modified
                common_methods = before_symbols['methods'] & after_symbols['methods']
                common_fields = before_symbols['fields'] & after_symbols['fields']
                common_annotations = before_symbols['annotations'] & after_symbols['annotations']

                for method_sig in common_methods:
                    before_full_code = before_methods_map.get(method_sig, {}).get('full_code', '')
                    after_full_code = after_methods_map.get(method_sig, {}).get('full_code', '')
                    file_results.append({
                        "before_path": before_file,
                        "after_path": after_file,
                        "symbol": method_sig,
                        "kind": "method",
                        "change_type": "modified",
                        "before_fix": before_full_code,
                        "after_fix": after_full_code,
                        "source": "tree-sitter"
                    })

                for field_sig in common_fields:
                    before_full_code = before_fields_map.get(field_sig, {}).get('full_code', '')
                    after_full_code = after_fields_map.get(field_sig, {}).get('full_code', '')
                    file_results.append({
                        "before_path": before_file,
                        "after_path": after_file,
                        "symbol": field_sig,
                        "kind": "field",
                        "change_type": "modified",
                        "before_fix": before_full_code,
                        "after_fix": after_full_code,
                        "source": "tree-sitter"
                    })

                for annotation_sig in common_annotations:
                    before_full_code = before_annotations_map.get(annotation_sig, {}).get('full_code', '')
                    after_full_code = after_annotations_map.get(annotation_sig, {}).get('full_code', '')
                    file_results.append({
                        "before_path": before_file,
                        "after_path": after_file,
                        "symbol": annotation_sig,
                        "kind": "annotation",
                        "change_type": "modified",
                        "before_fix": before_full_code,
                        "after_fix": after_full_code,
                        "source": "tree-sitter"
                    })
                    
            except Exception as e:
                logger.error(f"GumTree failed for {rel_path}: {e}, using fallback")
                # Fallback strategy: mark all common symbols as possibly modified
                common_methods = before_symbols['methods'] & after_symbols['methods']
                common_fields = before_symbols['fields'] & after_symbols['fields']
                common_annotations = before_symbols['annotations'] & after_symbols['annotations']

                for method_sig in common_methods:
                    before_full_code = before_methods_map.get(method_sig, {}).get('full_code', '')
                    after_full_code = after_methods_map.get(method_sig, {}).get('full_code', '')
                    file_results.append({
                        "before_path": before_file,
                        "after_path": after_file,
                        "symbol": method_sig,
                        "kind": "method",
                        "change_type": "modified",
                        "before_fix": before_full_code,
                        "after_fix": after_full_code,
                        "source": "tree-sitter"
                    })

                for field_sig in common_fields:
                    before_full_code = before_fields_map.get(field_sig, {}).get('full_code', '')
                    after_full_code = after_fields_map.get(field_sig, {}).get('full_code', '')
                    file_results.append({
                        "before_path": before_file,
                        "after_path": after_file,
                        "symbol": field_sig,
                        "kind": "field",
                        "change_type": "modified",
                        "before_fix": before_full_code,
                        "after_fix": after_full_code,
                        "source": "tree-sitter"
                    })

                for annotation_sig in common_annotations:
                    before_full_code = before_annotations_map.get(annotation_sig, {}).get('full_code', '')
                    after_full_code = after_annotations_map.get(annotation_sig, {}).get('full_code', '')
                    file_results.append({
                        "before_path": before_file,
                        "after_path": after_file,
                        "symbol": annotation_sig,
                        "kind": "annotation",
                        "change_type": "modified",
                        "before_fix": before_full_code,
                        "after_fix": after_full_code,
                        "source": "tree-sitter"
                    })
            
            results.extend(file_results)

    # If no method-level changes detected across all files, add all methods from all changed files (non-test) as candidates
    if not any(r['kind'] == 'method' for r in results):
        logger.info("No method-level changes detected across all files. Adding all methods from all changed files as candidates.")

        for file_info in changed_files:
            rel_path = file_info["path"]

            # Decide whether to parse before or after version based on file status
            if file_info['status'].startswith('D'):
                file_to_parse = os.path.join(before_dir, rel_path)
                change_type = "removed"
                path_in_result = before_file  # Ensure path is correct
            else:
                file_to_parse = os.path.join(after_dir, rel_path)
                change_type = "modified"  # General fallback status
                path_in_result = after_file

            if not os.path.exists(file_to_parse):
                continue

            try:
                # Parse file to get all methods
                symbols = _parse_java_symbols(file_to_parse)
                methods_map = _build_method_location_map(file_to_parse)

                all_methods = symbols.get('methods', set())
                for method_sig in all_methods:
                    # Avoid duplicate additions
                    if not any(r['symbol'] == method_sig and r['path'] == path_in_result and r['kind'] == 'method' for r in results):
                        full_code = methods_map.get(method_sig, {}).get('full_code', '')
                        results.append({
                            "path": path_in_result,
                            "symbol": method_sig,
                            "kind": "method",
                            "change_type": change_type,
                            "description": full_code,
                            "source": "tree-sitter"
                        })
            except Exception as e:
                logger.error(f"Failed to process {rel_path} during fallback method addition: {e}")

    # Deduplicate
    uniq = {}
    final_results = []
    for x in results:
        # For modified type, use before_path and after_path; for other types use path
        path_key = x.get("path", "") if "path" in x else f"{x.get('before_path', '')}|{x.get('after_path', '')}"
        key = (path_key, x.get("symbol", ""), x.get("change_type", ""), x.get("kind", ""))
        if key not in uniq:
            uniq[key] = x
            final_results.append(x)

    return final_results


def ast_diff_methods(repo_path: str, before_sha: str, after_sha: str, before_dir: str = None, after_dir: str = None) -> List[Dict[str, Any]]:
    """
    Execute AST difference analysis using Tree-sitter + GumTree

    Args:
        repo_path: Path to git repository (for git operations)
        before_sha: Commit hash for before version
        after_sha: Commit hash for after version
        before_dir: Optional path to before checkout (if None, uses parent_dir/before)
        after_dir: Optional path to after checkout (if None, uses parent_dir/after)
    """
    try:
        # Load changed files from metadata (optimized checkout)
        # repo_path IS the directory containing shas.json
        shas_file = Path(repo_path) / "shas.json" if repo_path else None

        if not (shas_file and shas_file.exists()):
            raise FileNotFoundError(f"shas.json not found at {shas_file}")

        metadata = json.loads(shas_file.read_text(encoding='utf-8'))
        if 'changed_files' not in metadata:
            raise ValueError(f"'changed_files' key not found in metadata")

        all_changed_files = metadata['changed_files']
        logger.info(f"Loaded {len(all_changed_files)} changed files from metadata")

        # Separate test files from non-test files
        test_files = [f for f in all_changed_files if "test" in f['path'].lower()]
        non_test_files = [f for f in all_changed_files if "test" not in f['path'].lower()]

        logger.info(f"Found {len(non_test_files)} changed non-test files:")
        for file_info in non_test_files:
            logger.info(f"  - {file_info['status']}: {file_info['path']}")

        logger.info(f"Found {len(test_files)} changed test files:")
        for file_info in test_files:
            logger.info(f"  - {file_info['status']}: {file_info['path']}")

        if not all_changed_files:
            logger.info("No changed java files found")
            return []

        # Use provided directories or fall back to old behavior
        if before_dir is None or after_dir is None:
            parent_dir = Path(repo_path).parent.as_posix()
            before_dir = before_dir or os.path.join(parent_dir, "before")
            after_dir = after_dir or os.path.join(parent_dir, "after")

        if not os.path.exists(before_dir) or not os.path.exists(after_dir):
            msg = f"Required directories '{before_dir}' or '{after_dir}' not found. Ensure checkout_pair ran successfully."
            raise RuntimeError(msg)

        # Process non-test files
        non_test_changes = diff_with_gumtree_dir(before_dir, after_dir, non_test_files)
        output_filename = os.getenv("AST_DIFF_OUTPUT", "ast_diff_output.json")
        try:
            logger.info(f"Writing AST diff for non-test files to {output_filename}")
            with open(output_filename, 'w', encoding='utf-8') as outfile:
                json.dump(non_test_changes, outfile, indent=2, ensure_ascii=False)
            logger.info(f"Successfully wrote {len(non_test_changes)} changes to {output_filename}")
        except Exception as e:
            logger.error(f"Failed to write AST diff output to file: {e}")

        # Process test files
        test_changes = diff_methods_for_test_files(before_dir, after_dir, test_files)
        test_output_filename = os.getenv("AST_DIFF_TEST_OUTPUT", "ast_diff_test_output.json")
        try:
            logger.info(f"Writing AST diff for test files to {test_output_filename}")
            with open(test_output_filename, 'w', encoding='utf-8') as outfile:
                json.dump(test_changes, outfile, indent=2, ensure_ascii=False)
            logger.info(f"Successfully wrote {len(test_changes)} changes to {test_output_filename}")
        except Exception as e:
            logger.error(f"Failed to write test AST diff output to file: {e}")

        return non_test_changes, test_changes

    except Exception as e:
        logger.error(f"AST diff analysis failed: {type(e).__name__}: {e}")
        raise RuntimeError(f"Tree-sitter + GumTree analysis failed: {e}") from e


def diff_methods_for_test_files(before_dir: str, after_dir: str, changed_files: List[Dict[str, str]]) -> List[Dict[str, Any]]:
    """
    Difference detection for test files, focusing only on method additions, deletions, and modifications
    """
    results = []
    gum = _which(GUMTREE_BIN)
    if not gum:
        raise FileNotFoundError("gumtree not found. Set GUMTREE_BIN or put it on PATH.")

    for file_info in changed_files:
        status, rel_path = file_info["status"], file_info["path"]
        before_file = os.path.join(before_dir, rel_path)
        after_file = os.path.join(after_dir, rel_path)

        if (not os.path.exists(after_file) and status.startswith('A')) or \
           (not os.path.exists(before_file) and status.startswith('D')) or \
           ((status.startswith('M') or status.startswith('R')) and \
            (not os.path.exists(before_file) or not os.path.exists(after_file))):
            continue

        if status.startswith('A'):
            after_symbols = _parse_java_symbols(after_file)
            after_methods_map = _build_method_location_map(after_file)
            for method_sig in after_symbols.get('methods', set()):
                full_code = after_methods_map.get(method_sig, {}).get('full_code', '')
                results.append({
                    "path": after_file, "symbol": method_sig, "kind": "method",
                    "change_type": "added", "description": full_code, "source": "tree-sitter"
                })

        elif status.startswith('D'):
            before_symbols = _parse_java_symbols(before_file)
            before_methods_map = _build_method_location_map(before_file)
            for method_sig in before_symbols.get('methods', set()):
                full_code = before_methods_map.get(method_sig, {}).get('full_code', '')
                results.append({
                    "path": before_file, "symbol": method_sig, "kind": "method",
                    "change_type": "removed", "description": full_code, "source": "tree-sitter"
                })

        elif status.startswith('M') or status.startswith('R'):
            before_symbols = _parse_java_symbols(before_file)
            after_symbols = _parse_java_symbols(after_file)
            before_methods_map = _build_method_location_map(before_file)
            after_methods_map = _build_method_location_map(after_file)
            
            added_methods = after_symbols.get('methods', set()) - before_symbols.get('methods', set())
            deleted_methods = before_symbols.get('methods', set()) - after_symbols.get('methods', set())

            for method_sig in added_methods:
                full_code = after_methods_map.get(method_sig, {}).get('full_code', '')
                results.append({
                    "path": after_file, "symbol": method_sig, "kind": "method",
                    "change_type": "added", "description": full_code, "source": "tree-sitter"
                })
            
            for method_sig in deleted_methods:
                full_code = before_methods_map.get(method_sig, {}).get('full_code', '')
                results.append({
                    "path": after_file, "symbol": method_sig, "kind": "method",
                    "change_type": "removed", "description": full_code, "source": "tree-sitter"
                })

            try:
                cmd = [gum, "textdiff", "-f", "json", before_file, after_file]
                p = subprocess.run(cmd, capture_output=True, text=True, timeout=60, 
                                 encoding='utf-8', errors='ignore')
                diff_data = json.loads(p.stdout) if p.stdout and p.stdout.strip() else {"actions": []}
                
                modified_symbols = _parse_gumtree_diff(diff_data, before_file, after_file, before_symbols)
                
                for method_sig in modified_symbols.get('methods', set()):
                    if method_sig in before_symbols.get('methods', set()) and method_sig in after_symbols.get('methods', set()):
                        before_full_code = before_methods_map.get(method_sig, {}).get('full_code', '')
                        after_full_code = after_methods_map.get(method_sig, {}).get('full_code', '')
                        results.append({
                            "before_path": before_file,
                            "after_path": after_file,
                            "symbol": method_sig,
                            "kind": "method",
                            "change_type": "modified",
                            "before_fix": before_full_code,
                            "after_fix": after_full_code,
                            "source": "tree-sitter+gumtree"
                        })
            except (subprocess.TimeoutExpired, json.JSONDecodeError) as e:
                logger.warning(f"Gumtree failed or timeout for test file {rel_path}: {e}. Falling back to signature diff.")
                common_methods = before_symbols.get('methods', set()) & after_symbols.get('methods', set())
                for method_sig in common_methods:
                    before_full_code = before_methods_map.get(method_sig, {}).get('full_code', '')
                    after_full_code = after_methods_map.get(method_sig, {}).get('full_code', '')
                    results.append({
                        "before_path": before_file,
                        "after_path": after_file,
                        "symbol": method_sig,
                        "kind": "method",
                        "change_type": "modified",
                        "before_fix": before_full_code,
                        "after_fix": after_full_code,
                        "source": "tree-sitter"
                    })

    # Deduplicate
    uniq = {}
    final_results = []
    for x in results:
        # For modified type, use before_path and after_path; for other types use path
        path_key = x.get("path", "") if "path" in x else f"{x.get('before_path', '')}|{x.get('after_path', '')}"
        key = (path_key, x.get("symbol", ""), x.get("change_type", ""))
        if key not in uniq:
            uniq[key] = x
            final_results.append(x)

    return final_results
